import os
import sys
from pathlib import Path

# scripts/verify/ -> 上两级为仓库根；可用 BID_REPO_ROOT 覆盖。
REPO_ROOT = Path(os.environ.get("BID_REPO_ROOT", Path(__file__).resolve().parents[2]))
BACKEND = str(REPO_ROOT / "backend")
sys.path.insert(0, BACKEND)
from database import SessionLocal
import models

db = SessionLocal()
TID = 1
TENDER = 1
print("=== tenders (tenant1) ===")
for t in db.query(models.Tender).filter(models.Tender.tenant_id == TID).all():
    print(f"  tender {t.id}: {t.title} status={t.status}")
print("=== solutions (tenant1) ===")
for s in db.query(models.Solution).filter(models.Solution.tenant_id == TID).all():
    nch = len(s.chapters or [])
    print(f"  sol {s.id}: tender={s.tender_id} name={s.name} status={s.status} ver={s.current_version} desc={'Y' if s.description else 'N'} chapters={nch}")
print("=== requirements (tender1) ===")
reqs = db.query(models.Requirement).filter(
    models.Requirement.tenant_id == TID, models.Requirement.tender_id == TENDER).all()
for r in reqs:
    print(f"  req {r.id}: [{r.category}/{r.requirement_type}] {r.name}")
print(f"  total reqs tender1 = {len(reqs)}")
print("=== score cards (tender1) ===")
for sc in db.query(models.ScoreCard).filter(
        models.ScoreCard.tenant_id == TID, models.ScoreCard.tender_id == TENDER).all():
    print(f"  card {sc.id}: {sc.name} total={sc.total_score} status={sc.status}")
    for it in sc.items:
        print(f"     item {it.id}: {it.name} w={it.weight} max={it.max_score} cur={it.current_score} cat={it.category} req_id={it.requirement_id}")
print("=== mappings for sol2 ===")
maps = db.query(models.SolutionRequirementMapping).filter(
    models.SolutionRequirementMapping.tenant_id == TID,
    models.SolutionRequirementMapping.solution_id == 2).all()
for m in maps:
    print(f"  map {m.id}: sec={m.section_id} req={m.requirement_id} score_item={m.score_item_id}")
print(f"  total mappings sol2 = {len(maps)}")
print("=== sol2 chapters/sections/contents ===")
for ch in db.query(models.SolutionChapter).filter(models.SolutionChapter.solution_id == 2).all():
    print(f"  ch {ch.id}: {ch.title} order={ch.order_index}")
    for sec in ch.sections:
        conts = db.query(models.SolutionContent).filter(models.SolutionContent.section_id == sec.id).all()
        print(f"     sec {sec.id}: {sec.title} contents={len(conts)}")
