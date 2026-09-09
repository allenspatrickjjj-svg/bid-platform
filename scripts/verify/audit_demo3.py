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

def audit_tender(tender_id):
    t = db.query(models.Tender).filter(models.Tender.id == tender_id).first()
    print(f"\n########## TENDER {tender_id}: {t.title} ##########")
    # requirements
    reqs = db.query(models.Requirement).filter(
        models.Requirement.tenant_id == TID, models.Requirement.tender_id == tender_id).all()
    print(f"requirements = {len(reqs)}")
    for r in reqs:
        print(f"   req {r.id}: [{r.category}/{r.requirement_type}] {r.name}")
    # score cards
    for sc in db.query(models.ScoreCard).filter(
            models.ScoreCard.tenant_id == TID, models.ScoreCard.tender_id == tender_id).all():
        print(f"scorecard {sc.id}: {sc.name} total={sc.total_score} status={sc.status}")
        for it in sc.items:
            print(f"   item {it.id}: {it.name} w={it.weight} max={it.max_score} cur={it.current_score} cat={it.category} req_id={it.requirement_id}")
    # solutions
    for s in db.query(models.Solution).filter(
            models.Solution.tenant_id == TID, models.Solution.tender_id == tender_id).all():
        print(f"--- SOL {s.id}: {s.name} status={s.status} ver={s.current_version} desc={'Y' if s.description else 'N'}")
        maps = db.query(models.SolutionRequirementMapping).filter(
            models.SolutionRequirementMapping.solution_id == s.id).all()
        print(f"    mappings = {len(maps)}: " + ", ".join(f"sec{m.section_id}/req{m.requirement_id}/item{m.score_item_id}" for m in maps))
        total_content = 0
        for ch in s.chapters:
            print(f"    ch {ch.id}: {ch.title}")
            for sec in ch.sections:
                conts = db.query(models.SolutionContent).filter(
                    models.SolutionContent.section_id == sec.id).all()
                total_content += len(conts)
                latest = conts[-1].content if conts else ""
                print(f"       sec {sec.id}: {sec.title} | contents={len(conts)} | len={len(latest or '')}")
        # existing reviews
        revs = db.query(models.ReviewResult).filter(
            models.ReviewResult.tenant_id == TID, models.ReviewResult.solution_id == s.id).all()
        print(f"    REVIEWS = {len(revs)}")
        for rv in revs[-3:]:
            niss = db.query(models.ReviewIssue).filter(models.ReviewIssue.review_id == rv.id).count()
            print(f"       review {rv.id}: mode={rv.execution_mode} ver={rv.solution_version} issues={niss} summary={rv.summary[:40]}")
        # existing simulations
        sims = db.query(models.ScoreSimulation).filter(
            models.ScoreSimulation.tenant_id == TID, models.ScoreSimulation.solution_id == s.id).all()
        print(f"    SIMULATIONS = {len(sims)}")
        for sm in sims[-3:]:
            print(f"       sim {sm.id}: expected={sm.expected_score} range=[{sm.score_range_min},{sm.score_range_max}] mode={sm.execution_mode}")

for tid in (1, 3):
    audit_tender(tid)
