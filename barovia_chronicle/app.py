"""FastAPI web app (server-rendered Jinja2 pages)."""
import html
import json
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, delete, select

from .config import Settings
from .db import (ENTITY_TYPES, Campaign, Correction, Diary, Entity, GameSession, GlossaryTerm, Mention, Note,
                 Player, Relation, Segment, SpeakerMap, get_or_404, make_engine)
from .pipeline import corrections
from .pipeline.chunk import fmt_time
from .pipeline.diaries import DM_SECTIONS
from .pipeline.runner import STAGES, Runner, real_backends, speaker_names

HERE = Path(__file__).parent
STATUS_ES = {"queued": "En cola", "running": "Procesando", "waiting_speakers": "Esperando asignar hablantes",
             "done": "Listo", "error": "Error"}


def md_to_html(md: str) -> str:
    """Minimal Markdown (headings, bullets, paragraphs) for diary export."""
    out, in_list = [], False
    for line in md.splitlines():
        text = html.escape(line.strip())
        text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
        is_item = text.startswith("- ")
        if in_list and not is_item:
            out.append("</ul>")
            in_list = False
        if m := re.match(r"(#{1,3}) (.*)", text):
            out.append(f"<h{len(m[1])}>{m[2]}</h{len(m[1])}>")
        elif is_item:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{text[2:]}</li>")
        elif text:
            out.append(f"<p>{text}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def create_app(settings: Settings | None = None, backends=None, start_worker: bool = True) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.db_path)
    if backends is None:
        if settings.backend == "fake":
            from .fakes import fake_backends
            backends = fake_backends()
        else:
            backends = real_backends(settings)
    runner = Runner(engine, settings, backends)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_worker:
            runner.start()
        yield

    app = FastAPI(title="Barovia Chronicle", lifespan=lifespan)
    app.state.runner = runner
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(fmt_time=fmt_time, STATUS_ES=STATUS_ES, STAGES=STAGES)
    templates.env.filters["md"] = md_to_html

    def db_dep():
        with Session(engine) as db:
            yield db

    def page(request: Request, name: str, **ctx):
        return templates.TemplateResponse(request, name, ctx)

    def back(url: str):
        return RedirectResponse(url, status_code=303)

    # ---------- campaigns ----------
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, db: Session = Depends(db_dep)):
        return page(request, "index.html", campaigns=db.exec(select(Campaign)).all())

    @app.post("/campaigns")
    def create_campaign(name: str = Form(...), db: Session = Depends(db_dep)):
        c = Campaign(name=name.strip())
        db.add(c)
        db.commit()
        return back(f"/campaigns/{c.id}")

    @app.get("/campaigns/{cid}", response_class=HTMLResponse)
    def campaign(request: Request, cid: int, db: Session = Depends(db_dep)):
        c = get_or_404(db, Campaign, cid)
        sessions = db.exec(select(GameSession).where(GameSession.campaign_id == cid)
                           .order_by(GameSession.number.desc())).all()
        return page(request, "campaign.html", c=c, sessions=sessions,
                    players=db.exec(select(Player).where(Player.campaign_id == cid)).all(),
                    glossary=db.exec(select(GlossaryTerm).where(GlossaryTerm.campaign_id == cid)).all(),
                    rules=db.exec(select(Correction).where(Correction.campaign_id == cid)).all(),
                    next_number=(sessions[0].number + 1) if sessions else 1)

    @app.post("/campaigns/{cid}/players")
    def add_player(cid: int, name: str = Form(...), character: str = Form(""), db: Session = Depends(db_dep)):
        db.add(Player(campaign_id=cid, name=name.strip(), character=character.strip()))
        if character.strip():
            db.add(Entity(campaign_id=cid, type="character", name=character.strip(),
                          description=f"Personaje jugador de {name.strip()}"))
        db.commit()
        return back(f"/campaigns/{cid}")

    @app.post("/players/{pid}/delete")
    def delete_player(pid: int, db: Session = Depends(db_dep)):
        p = get_or_404(db, Player, pid)
        db.delete(p)
        db.commit()
        return back(f"/campaigns/{p.campaign_id}")

    @app.post("/campaigns/{cid}/voice")
    def set_voice(cid: int, diary_voice: str = Form(...), db: Session = Depends(db_dep)):
        c = get_or_404(db, Campaign, cid)
        c.diary_voice = diary_voice.strip()
        db.add(c)
        db.commit()
        return back(f"/campaigns/{cid}")

    @app.post("/campaigns/{cid}/glossary")
    def add_term(cid: int, term: str = Form(...), db: Session = Depends(db_dep)):
        db.add(GlossaryTerm(campaign_id=cid, term=term.strip()))
        db.commit()
        return back(f"/campaigns/{cid}#glosario")

    @app.post("/glossary/{gid}/delete")
    def delete_term(gid: int, db: Session = Depends(db_dep)):
        g = get_or_404(db, GlossaryTerm, gid)
        db.delete(g)
        db.commit()
        return back(f"/campaigns/{g.campaign_id}#glosario")

    # ---------- corrections ----------
    def correction_targets(db: Session, cid: int):
        """(label, row, field) for every text field in the campaign that find&replace touches."""
        sids = [s.id for s in db.exec(select(GameSession).where(GameSession.campaign_id == cid))]
        for s in db.exec(select(Segment).where(Segment.session_id.in_(sids))):
            yield "Transcripción", s, "text"
        for n in db.exec(select(Note).where(Note.session_id.in_(sids))):
            yield "Notas", n, "text"
        for d in db.exec(select(Diary).where(Diary.session_id.in_(sids))):
            yield "Diarios", d, "text"
        for e in db.exec(select(Entity).where(Entity.campaign_id == cid)):
            yield "Entidades", e, "name"
            yield "Entidades", e, "description"

    @app.post("/campaigns/{cid}/corrections/preview", response_class=HTMLResponse)
    def preview_correction(request: Request, cid: int, find: str = Form(...), replace: str = Form(...),
                           case_sensitive: bool = Form(False), db: Session = Depends(db_dep)):
        counts: dict[str, int] = {}
        for label, row, f in correction_targets(db, cid):
            n = corrections.count(getattr(row, f), find, case_sensitive)
            if n:
                counts[label] = counts.get(label, 0) + n
        return page(request, "correction_preview.html", c=get_or_404(db, Campaign, cid), find=find,
                    replace=replace, case_sensitive=case_sensitive, counts=counts)

    @app.post("/campaigns/{cid}/corrections/apply")
    def apply_correction(cid: int, find: str = Form(...), replace: str = Form(...),
                         case_sensitive: bool = Form(False), save_rule: bool = Form(False),
                         add_glossary: bool = Form(False), db: Session = Depends(db_dep)):
        for _, row, f in correction_targets(db, cid):
            new = corrections.apply(getattr(row, f), find, replace, case_sensitive)
            if new != getattr(row, f):
                setattr(row, f, new)
                db.add(row)
        if save_rule:
            db.add(Correction(campaign_id=cid, find=find, replace=replace, case_sensitive=case_sensitive))
        if add_glossary:
            db.add(GlossaryTerm(campaign_id=cid, term=replace))
        db.commit()
        return back(f"/campaigns/{cid}#correcciones")

    @app.post("/corrections/{rid}/delete")
    def delete_rule(rid: int, db: Session = Depends(db_dep)):
        r = get_or_404(db, Correction, rid)
        db.delete(r)
        db.commit()
        return back(f"/campaigns/{r.campaign_id}#correcciones")

    # ---------- sessions ----------
    @app.post("/campaigns/{cid}/sessions")
    def upload_session(cid: int, number: int = Form(...), title: str = Form(""), dm_private_notes: str = Form(""),
                       wait_for_speakers: bool = Form(False), audio: UploadFile = File(...),
                       db: Session = Depends(db_dep)):
        gs = GameSession(campaign_id=cid, number=number, title=title.strip(), dm_private_notes=dm_private_notes,
                         wait_for_speakers=wait_for_speakers)
        db.add(gs)
        db.commit()
        dst = settings.session_dir(gs.id) / f"source{Path(audio.filename or '').suffix or '.audio'}"
        with dst.open("wb") as f:
            shutil.copyfileobj(audio.file, f)
        gs.audio_path = str(dst)
        db.add(gs)
        db.commit()
        runner.enqueue(gs.id)
        return back(f"/sessions/{gs.id}")

    @app.get("/sessions/{sid}", response_class=HTMLResponse)
    def session_page(request: Request, sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        return page(request, "session.html", gs=gs, c=db.get(Campaign, gs.campaign_id))

    @app.get("/sessions/{sid}/status")
    def session_status(sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        return JSONResponse({"status": gs.status, "stage": gs.stage, "progress": gs.progress,
                             "done": gs.done_list(), "error": gs.error})

    @app.post("/sessions/{sid}/retry")
    def retry(sid: int):
        runner.enqueue(sid)
        return back(f"/sessions/{sid}")

    @app.post("/sessions/{sid}/rerun")
    def rerun(sid: int, stage: str = Form(...)):
        runner.rerun_from(sid, stage)
        return back(f"/sessions/{sid}")

    @app.post("/sessions/{sid}/private-notes")
    def private_notes(sid: int, dm_private_notes: str = Form(""), db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        gs.dm_private_notes = dm_private_notes
        db.add(gs)
        db.commit()
        return back(f"/sessions/{sid}")

    @app.post("/sessions/{sid}/delete")
    def delete_session(sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        for model in (Segment, SpeakerMap, Note, Mention, Relation, Diary):
            db.exec(delete(model).where(model.session_id == sid))
        db.delete(gs)
        db.commit()
        shutil.rmtree(settings.session_dir(sid), ignore_errors=True)
        return back(f"/campaigns/{gs.campaign_id}")

    @app.get("/sessions/{sid}/audio")
    def audio(sid: int):
        return FileResponse(settings.session_dir(sid) / "audio.wav", media_type="audio/wav")

    @app.get("/sessions/{sid}/speakers", response_class=HTMLResponse)
    def speakers(request: Request, sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        segs = db.exec(select(Segment).where(Segment.session_id == sid)).all()
        labels: dict[str, list[Segment]] = {}
        for s in segs:
            labels.setdefault(s.speaker, []).append(s)
        samples = {lbl: sorted(ss, key=lambda s: s.end - s.start, reverse=True)[:3] for lbl, ss in sorted(labels.items())}
        players = db.exec(select(Player).where(Player.campaign_id == gs.campaign_id)).all()
        return page(request, "speakers.html", gs=gs, samples=samples, players=players,
                    counts={lbl: len(ss) for lbl, ss in labels.items()}, names=speaker_names(db, sid))

    @app.post("/sessions/{sid}/speakers")
    async def save_speakers(request: Request, sid: int, db: Session = Depends(db_dep)):
        form = await request.form()
        gs = get_or_404(db, GameSession, sid)
        db.exec(delete(SpeakerMap).where(SpeakerMap.session_id == sid))
        for key, value in form.items():
            if key.startswith("label:") and str(value).strip():
                db.add(SpeakerMap(session_id=sid, label=key[6:], name=str(value).strip()))
        gs.speakers_confirmed = True
        db.add(gs)
        db.commit()
        if gs.status == "waiting_speakers":
            runner.enqueue(sid)
        return back(f"/sessions/{sid}")

    @app.get("/sessions/{sid}/transcript", response_class=HTMLResponse)
    def transcript(request: Request, sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        segs = db.exec(select(Segment).where(Segment.session_id == sid).order_by(Segment.idx)).all()
        return page(request, "transcript.html", gs=gs, segs=segs, names=speaker_names(db, sid))

    @app.post("/segments/{seg_id}")
    def edit_segment(seg_id: int, text: str = Form(...), db: Session = Depends(db_dep)):
        s = get_or_404(db, Segment, seg_id)
        s.text = text.strip()
        db.add(s)
        db.commit()
        return back(f"/sessions/{s.session_id}/transcript#seg-{s.idx}")

    @app.get("/sessions/{sid}/notes", response_class=HTMLResponse)
    def notes(request: Request, sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        all_notes = db.exec(select(Note).where(Note.session_id == sid)).all()
        return page(request, "notes.html", gs=gs, sections=[(t, [n for n in all_notes if n.kind == k])
                                                             for k, t in DM_SECTIONS])

    @app.get("/sessions/{sid}/diaries", response_class=HTMLResponse)
    def diaries(request: Request, sid: int, db: Session = Depends(db_dep)):
        gs = get_or_404(db, GameSession, sid)
        ds = {d.kind: d for d in db.exec(select(Diary).where(Diary.session_id == sid))}
        return page(request, "diaries.html", gs=gs, dm=ds.get("dm"), player=ds.get("player"))

    @app.post("/diaries/{did}")
    def save_diary(did: int, text: str = Form(...), action: str = Form("save"), db: Session = Depends(db_dep)):
        d = get_or_404(db, Diary, did)
        d.text = text
        d.status = {"approve": "approved", "unapprove": "draft"}.get(action, d.status)
        db.add(d)
        db.commit()
        return back(f"/sessions/{d.session_id}/diaries")

    @app.get("/diaries/{did}/export.md")
    def export_md(did: int, db: Session = Depends(db_dep)):
        d = get_or_404(db, Diary, did)
        return PlainTextResponse(d.text, media_type="text/markdown; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="sesion-{db.get(GameSession, d.session_id).number}-{d.kind}.md"'})

    @app.get("/diaries/{did}/export.html", response_class=HTMLResponse)
    def export_html(request: Request, did: int, db: Session = Depends(db_dep)):
        d = get_or_404(db, Diary, did)
        return page(request, "export.html", d=d, gs=db.get(GameSession, d.session_id))

    # ---------- lore ----------
    @app.get("/campaigns/{cid}/lore", response_class=HTMLResponse)
    def lore(request: Request, cid: int, db: Session = Depends(db_dep)):
        c = get_or_404(db, Campaign, cid)
        entities = db.exec(select(Entity).where(Entity.campaign_id == cid).order_by(Entity.name)).all()
        return page(request, "lore.html", c=c, entities=entities, types=ENTITY_TYPES)

    @app.get("/campaigns/{cid}/lore.json")
    def lore_json(cid: int, db: Session = Depends(db_dep)):
        number = {s.id: s.number for s in db.exec(select(GameSession).where(GameSession.campaign_id == cid))}
        sessions_of: dict[int, list[int]] = {}
        for m in db.exec(select(Mention).where(Mention.session_id.in_(list(number)))):
            sessions_of.setdefault(m.entity_id, []).append(number[m.session_id])
        nodes = [{"data": {"id": f"e{e.id}", "eid": e.id, "label": e.name, "type": e.type,
                           "description": e.description, "aliases": e.alias_list(),
                           "sessions": sorted(set(sessions_of.get(e.id, [])))}}
                 for e in db.exec(select(Entity).where(Entity.campaign_id == cid))]
        edges = [{"data": {"id": f"r{r.id}", "source": f"e{r.src_id}", "target": f"e{r.dst_id}",
                           "label": r.label, "session": number.get(r.session_id)}}
                 for r in db.exec(select(Relation).where(Relation.campaign_id == cid))]
        return {"nodes": nodes, "edges": edges}

    @app.post("/entities/{eid}")
    def edit_entity(eid: int, name: str = Form(...), type: str = Form(...), description: str = Form(""),
                    db: Session = Depends(db_dep)):
        e = get_or_404(db, Entity, eid)
        e.name, e.type, e.description = name.strip(), type if type in ENTITY_TYPES else e.type, description.strip()
        db.add(e)
        db.commit()
        return back(f"/campaigns/{e.campaign_id}/lore")

    @app.post("/entities/{eid}/merge")
    def merge_entity(eid: int, into_id: int = Form(...), db: Session = Depends(db_dep)):
        e, into = get_or_404(db, Entity, eid), get_or_404(db, Entity, into_id)
        if e.id != into.id:
            for r in db.exec(select(Relation).where((Relation.src_id == eid) | (Relation.dst_id == eid))):
                r.src_id = into.id if r.src_id == eid else r.src_id
                r.dst_id = into.id if r.dst_id == eid else r.dst_id
                if r.src_id == r.dst_id:
                    db.delete(r)
                else:
                    db.add(r)
            for m in db.exec(select(Mention).where(Mention.entity_id == eid)):
                m.entity_id = into.id
                db.add(m)
            into.aliases = json.dumps(list(dict.fromkeys([*into.alias_list(), e.name, *e.alias_list()])),
                                      ensure_ascii=False)
            into.description = into.description or e.description
            db.add(into)
            db.delete(e)
            db.commit()
        return back(f"/campaigns/{into.campaign_id}/lore")

    @app.post("/entities/{eid}/delete")
    def delete_entity(eid: int, db: Session = Depends(db_dep)):
        e = get_or_404(db, Entity, eid)
        db.exec(delete(Relation).where((Relation.src_id == eid) | (Relation.dst_id == eid)))
        db.exec(delete(Mention).where(Mention.entity_id == eid))
        db.delete(e)
        db.commit()
        return back(f"/campaigns/{e.campaign_id}/lore")

    return app
