import os
import sys
import time
import json
import shutil
import tempfile
from pathlib import Path

# Add backend to sys.path
backend_dir = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(backend_dir))

from fastapi.testclient import TestClient
from app.config import settings
from app.database.connection import Database
from app.database.migrations.runner import MigrationRunner
from app.services.auth import auth_service
import app.database.connection as db_conn_mod
import app.routers.health as r_health
import app.routers.terms as r_terms
import app.routers.subjects as r_subjects
import app.routers.topics as r_topics
import app.routers.questions as r_questions
import app.routers.attempts as r_attempts
import app.routers.study_sessions as r_study_sessions
import app.routers.analytics as r_analytics
import app.routers.backups as r_backups
import app.routers.quotes as r_quotes
import app.routers.settings as r_settings
import app.routers.materials as r_materials
from app.main import app as fastapi_app

def run_e2e_workflow():
    source_pdf = Path("/Users/pratikpradeshi/Library/Application Support/PracticeGO/materials/666e58ad4a238c169de31607f8aff7ba2540451e0216b21f8aa86460e8ef4e27_TC_2.pdf")
    if not source_pdf.exists():
        print(f"ERROR: Source PDF {source_pdf} does not exist!")
        sys.exit(1)

    temp_dir = tempfile.mkdtemp(prefix="practicego_e2e_audit_")
    results = {
        "execution_time_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "test_pdf": str(source_pdf),
        "steps": {}
    }

    try:
        db_path = Path(temp_dir) / "disposable_e2e.sqlite"
        disposable_db = Database(db_path=db_path)
        runner = MigrationRunner(disposable_db)
        runner.run_migrations()

        # Isolated materials storage
        materials_dir = Path(temp_dir) / "materials"
        materials_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(materials_dir, 0o700)

        # Monkeypatch db and materials_dir everywhere
        settings.materials_dir = materials_dir
        db_conn_mod.db = disposable_db
        r_health.db = disposable_db
        r_terms.db = disposable_db
        r_subjects.db = disposable_db
        r_topics.db = disposable_db
        r_questions.db = disposable_db
        r_attempts.db = disposable_db
        r_study_sessions.db = disposable_db
        r_analytics.db = disposable_db
        r_backups.db = disposable_db
        r_quotes.db = disposable_db
        r_settings.db = disposable_db
        r_materials.db = disposable_db
        r_materials.material_service._materials_dir = materials_dir

        token = auth_service.active_token or auth_service.initialize()
        client = TestClient(fastapi_app)
        client.headers.update({
            "Authorization": f"Bearer {token}",
            "Origin": "http://127.0.0.1:5173"
        })

        print("=== STEP 1: Upload TC_2.pdf ===")
        with open(source_pdf, "rb") as f:
            pdf_bytes = f.read()

        t0 = time.perf_counter()
        upload_resp = client.post(
            "/api/v1/materials/upload",
            files={"file": ("TC_2.pdf", pdf_bytes, "application/pdf")},
            data={"subject_id": "ips"}
        )
        t_upload = time.perf_counter() - t0
        print(f"Upload status: {upload_resp.status_code}, time: {t_upload:.3f}s")
        assert upload_resp.status_code == 201, f"Upload failed: {upload_resp.text}"
        doc_data = upload_resp.json()
        doc_id = doc_data["id"]
        print(f"Uploaded doc_id: {doc_id}, page_count: {doc_data.get('page_count')}")
        results["steps"]["1_upload"] = {
            "status_code": upload_resp.status_code,
            "doc_id": doc_id,
            "filename": doc_data["filename"],
            "sha256": doc_data.get("sha256") or doc_id.split("_")[-1],
            "page_count": doc_data.get("page_count"),
            "duration_s": round(t_upload, 4)
        }

        print("\n=== STEP 2 & 3: Run Native OCR Recognition ===")
        t0 = time.perf_counter()
        ocr_resp = client.post(
            f"/api/v1/materials/{doc_id}/run-ocr",
            params={"dpi": 200, "recognition_level": "accurate"}
        )
        t_ocr = time.perf_counter() - t0
        print(f"OCR status: {ocr_resp.status_code}, time: {t_ocr:.3f}s")
        assert ocr_resp.status_code == 200, f"OCR failed: {ocr_resp.text}"
        ocr_run = ocr_resp.json()
        run_id = ocr_run["id"]
        print(f"OCR run_id: {run_id}, status: {ocr_run['status']}, total_pages: {ocr_run['total_pages']}, lines: {ocr_run['total_lines']}")
        assert ocr_run["total_pages"] == 22, f"Expected 22 pages, got {ocr_run['total_pages']}"
        assert ocr_run["status"] == "completed"
        results["steps"]["2_3_run_ocr"] = {
            "status_code": ocr_resp.status_code,
            "run_id": run_id,
            "status": ocr_run["status"],
            "total_pages": ocr_run["total_pages"],
            "pages_with_text": ocr_run["pages_with_text"],
            "total_lines": ocr_run["total_lines"],
            "engine": ocr_run["engine"],
            "duration_ms": ocr_run.get("duration_ms"),
            "peak_rss_mb": round((ocr_run.get("peak_rss_bytes") or 0) / (1024 * 1024), 2),
            "wall_duration_s": round(t_ocr, 4)
        }

        print("\n=== STEP 4: Review Workspace Inspection ===")
        # Summary statistics
        review_resp = client.get(f"/api/v1/materials/{doc_id}/review")
        assert review_resp.status_code == 200
        review_data = review_resp.json()
        total_pages = review_data["latest_run"]["total_pages"]
        prog = review_data["review_progress"]
        total_regions = prog["total_regions"]
        pending_count = prog["pending_count"]
        print(f"Total pages: {total_pages}, Total regions: {total_regions}, Pending (unreviewed): {pending_count}")
        assert total_pages == 22
        assert total_regions > 0
        assert pending_count == total_regions
        assert len(review_data["pages"]) == 22

        # Navigate pages: Page 1, Page 11, Page 16
        nav_results = {}
        for p in [1, 11, 16]:
            p_resp = client.get(f"/api/v1/materials/{doc_id}/pages/{p}/review")
            assert p_resp.status_code == 200, f"Page {p} review failed: {p_resp.text}"
            p_data = p_resp.json()
            reg_types = [r["primary_type"] for r in p_data["regions"]]
            has_math = any(r["primary_type"] == "mathematical_notation" or "math" in r.get("specialized_analysis", {}) for r in p_data["regions"])
            has_code = any(r["primary_type"] == "code" or "code" in r.get("specialized_analysis", {}) for r in p_data["regions"])
            print(f"Page {p}: {len(p_data['regions'])} regions, has_math: {has_math}, has_code: {has_code}")
            nav_results[f"page_{p}"] = {
                "page_number": p,
                "region_count": len(p_data["regions"]),
                "primary_types": reg_types,
                "has_math": has_math,
                "has_code": has_code
            }

        # Page image render check (Page 11)
        img_resp = client.get(f"/api/v1/materials/{doc_id}/pages/11/image?dpi=150")
        assert img_resp.status_code == 200
        assert img_resp.headers["content-type"] == "image/png"
        assert len(img_resp.content) > 1000
        print(f"Page 11 image rendered: {len(img_resp.content)} bytes PNG")

        # Region crop render check (Page 11, Region 1)
        crop_resp = client.get(f"/api/v1/materials/{doc_id}/pages/11/regions/1/crop?dpi=150")
        assert crop_resp.status_code == 200
        assert crop_resp.headers["content-type"] == "image/png"
        assert len(crop_resp.content) > 500
        print(f"Page 11 Region 1 crop rendered: {len(crop_resp.content)} bytes PNG")

        results["steps"]["4_review_workspace"] = {
            "summary": {
                "total_pages": total_pages,
                "total_regions": total_regions,
                "pending_count": pending_count
            },
            "page_navigation": nav_results,
            "page_image_bytes": len(img_resp.content),
            "region_crop_bytes": len(crop_resp.content)
        }

        print("\n=== STEP 5: Student Review Actions (Accept, Edit, Mark Unreadable) ===")
        # Page 16 regions (has 7 regions, including code and prose)
        p16_data = client.get(f"/api/v1/materials/{doc_id}/pages/16/review").json()
        regions_p16 = p16_data["regions"]
        assert len(regions_p16) >= 3, f"Page 16 has {len(regions_p16)} regions, expected >= 3"

        r_accept = regions_p16[0]
        r_edit = regions_p16[1]
        r_unreadable = regions_p16[2]

        # 5a: Accept region
        act_accept = client.post(
            f"/api/v1/materials/{doc_id}/regions/{r_accept['id']}/correct",
            json={"action": "accept", "notes": "Verified correct by student"}
        )
        assert act_accept.status_code == 200, f"Accept failed: {act_accept.text}"
        acc_json = act_accept.json()
        print(f"Accepted region {r_accept['id']}: action={acc_json['action']}")

        # 5b: Edit region
        edited_text = r_edit["raw_text"] + " [Student Corrected: verified bounds O(N log N)]"
        act_edit = client.post(
            f"/api/v1/materials/{doc_id}/regions/{r_edit['id']}/correct",
            json={
                "action": "edit",
                "corrected_text": edited_text,
                "notes": "Fixed notation subscript"
            }
        )
        assert act_edit.status_code == 200, f"Edit failed: {act_edit.text}"
        edit_json = act_edit.json()
        print(f"Edited region {r_edit['id']}: action={edit_json['action']}, corrected_text='{edit_json['corrected_text'][-45:]}'")

        # 5c: Mark unreadable
        act_unreadable = client.post(
            f"/api/v1/materials/{doc_id}/regions/{r_unreadable['id']}/correct",
            json={"action": "mark_unreadable", "notes": "Smudged margin notes"}
        )
        assert act_unreadable.status_code == 200, f"Unreadable failed: {act_unreadable.text}"
        unread_json = act_unreadable.json()
        print(f"Marked unreadable region {r_unreadable['id']}: action={unread_json['action']}")

        # 5d: Verify machine suggestions are NOT pre-applied
        # Check any pending region with specialized analysis
        pending_regions = [r for r in regions_p16 if r["id"] not in [r_accept["id"], r_edit["id"], r_unreadable["id"]]]
        suggestion_isolation_verified = False
        for pr in pending_regions:
            spec = pr.get("specialized_analysis") or {}
            if spec.get("code") or spec.get("math"):
                # Effective text should equal raw_text, not suggestions
                assert pr["effective_text"] == pr["raw_text"]
                assert pr["review_status"] == "pending"
                suggestion_isolation_verified = True
                print(f"Verified suggestion isolation on region {pr['id']}: review_status=pending, raw matches effective.")
                break

        results["steps"]["5_review_actions"] = {
            "accepted_region": {
                "id": r_accept["id"],
                "raw_text": r_accept["raw_text"],
                "action": acc_json["action"]
            },
            "edited_region": {
                "id": r_edit["id"],
                "raw_text": r_edit["raw_text"],
                "corrected_text": edit_json["corrected_text"],
                "action": edit_json["action"]
            },
            "unreadable_region": {
                "id": r_unreadable["id"],
                "raw_text": r_unreadable["raw_text"],
                "action": unread_json["action"]
            },
            "suggestion_isolation_verified": suggestion_isolation_verified
        }

        print("\n=== STEP 6: Persistence & Audit Log Verification (Reload) ===")
        # Re-fetch document review summary
        re_review = client.get(f"/api/v1/materials/{doc_id}/review").json()
        prog2 = re_review["review_progress"]
        reviewed_total = prog2["accepted_count"] + prog2["edited_count"] + prog2["unreadable_count"]
        print(f"Reloaded review: reviewed_total={reviewed_total}, pending_count={prog2['pending_count']}")
        assert reviewed_total == 3
        assert prog2["pending_count"] == prog2["total_regions"] - 3

        # Re-fetch page 16 detail
        re_p16 = client.get(f"/api/v1/materials/{doc_id}/pages/16/review").json()
        re_regions = {r["id"]: r for r in re_p16["regions"]}

        assert re_regions[r_accept["id"]]["review_status"] == "accepted"
        assert re_regions[r_accept["id"]]["effective_text"] == r_accept["raw_text"]

        assert re_regions[r_edit["id"]]["review_status"] == "edited"
        assert re_regions[r_edit["id"]]["effective_text"] == edited_text

        assert re_regions[r_unreadable["id"]]["review_status"] == "unreadable"
        assert re_regions[r_unreadable["id"]]["effective_text"] == "[UNREADABLE]"

        # Check audit log history endpoint for the edited region
        hist_resp = client.get(f"/api/v1/materials/{doc_id}/regions/{r_edit['id']}/history")
        assert hist_resp.status_code == 200
        history_records = hist_resp.json()
        print(f"History count for edited region {r_edit['id']}: {len(history_records)}")
        assert len(history_records) >= 1
        assert history_records[0]["action"] == "edit"
        assert history_records[0]["corrected_text"] == edited_text

        results["steps"]["6_persistence_verification"] = {
            "reviewed_count": reviewed_total,
            "pending_count": prog2["pending_count"],
            "reloaded_statuses": {
                "accepted_status": re_regions[r_accept["id"]]["review_status"],
                "edited_status": re_regions[r_edit["id"]]["review_status"],
                "edited_effective_text": re_regions[r_edit["id"]]["effective_text"],
                "unreadable_status": re_regions[r_unreadable["id"]]["review_status"],
                "unreadable_effective_text": re_regions[r_unreadable["id"]]["effective_text"]
            },
            "history_audit_trail_entries": len(history_records)
        }

        print("\n=== STEP 7: Syllabus Extraction from Reviewed Material ===")
        extract_resp = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
        assert extract_resp.status_code == 200, f"Extraction failed: {extract_resp.text}"
        staged = extract_resp.json()
        topics_found = staged.get("total_topics_found", 0)
        subtopics_found = staged.get("total_subtopics_found", 0)
        print(f"Extraction result: {topics_found} topics, {subtopics_found} subtopics, subject: {staged.get('subject_id')}")
        assert topics_found > 0, "Expected at least 1 topic found from TC_2.pdf"

        # Inspect 4-level hierarchy (Unit -> Chapter -> Topic -> Subtopic)
        hierarchy_sample = []
        for t in staged.get("topics", [])[:5]:
            hierarchy_sample.append({
                "temp_id": t["temp_id"],
                "unit_title": t.get("unit_title"),
                "chapter_title": t.get("chapter_title"),
                "title": t["title"],
                "subtopics_count": len(t.get("subtopics", [])),
                "subtopics": [st["title"] for st in t.get("subtopics", [])][:3],
                "provenance": t.get("provenance")
            })
        print(f"Hierarchy sample (first topic): {hierarchy_sample[0]}")

        # Check effective text usage: verify unreadable region text is NOT in any topic/subtopic
        all_syllabus_text = " ".join([
            f"{t.get('unit_title', '')} {t.get('chapter_title', '')} {t.get('title', '')} {' '.join([st.get('title', '') for st in t.get('subtopics', [])])}"
            for t in staged.get("topics", [])
        ])
        assert r_unreadable["raw_text"] not in all_syllabus_text, "Unreadable text leaked into syllabus extraction!"

        results["steps"]["7_syllabus_extraction"] = {
            "status_code": extract_resp.status_code,
            "total_topics_found": topics_found,
            "total_subtopics_found": subtopics_found,
            "hierarchy_sample": hierarchy_sample,
            "unreadable_text_leak_prevented": True
        }

        print("\n=== STEP 8: Batch Approval and Canonical Learning Status Verification ===")
        # Prepare batch approval payload
        # Prefer topics that include subtopics so full hierarchy is verified
        topics_with_sub = [t for t in staged["topics"] if len(t.get("subtopics", [])) > 0]
        other_topics = [t for t in staged["topics"] if len(t.get("subtopics", [])) == 0]
        approval_pool = (topics_with_sub + other_topics)[:3]

        selected_topics = []
        for t in approval_pool:
            selected_topics.append({
                "temp_id": t["temp_id"],
                "title": t["title"],
                "unit_title": t.get("unit_title"),
                "chapter_title": t.get("chapter_title"),
                "description": t.get("description"),
                "sort_order": t.get("sort_order", 1),
                "is_approved": True,
                "subtopics": [
                    {
                        "title": st["title"],
                        "sort_order": st.get("sort_order", 1),
                        "provenance_snippet": st.get("provenance", {}).get("text_snippet")
                    }
                    for st in t.get("subtopics", [])
                ],
                "provenance": t.get("provenance")
            })

        batch_payload = {
            "document_id": doc_id,
            "subject_id": "ips",
            "topics": selected_topics
        }

        batch_resp = client.post("/api/v1/topics/batch-approve", json=batch_payload)
        assert batch_resp.status_code == 200, f"Batch approve failed: {batch_resp.text}"
        batch_result = batch_resp.json()
        print(f"Batch approved: {batch_result['approved_topics_count']} topics, {batch_result['created_subtopics_count']} created subtopics")
        assert batch_result["approved_topics_count"] == len(selected_topics)

        # Direct database checks
        conn = disposable_db.get_connection()
        saved_topics = conn.execute(
            "SELECT id, title, unit_title, chapter_title, learning_status, sort_order FROM topics WHERE subject_id = 'ips' AND id IN ({});".format(
                ",".join([f"'{tid}'" for tid in batch_result["saved_topic_ids"]])
            )
        ).fetchall()

        print("\nVerifying database records:")
        for st in saved_topics:
            print(f"  Topic: id={st['id']}, title='{st['title']}', unit='{st['unit_title']}', chapter='{st['chapter_title']}', status='{st['learning_status']}'")
            assert st["learning_status"] == "not_started", f"Expected 'not_started', got {st['learning_status']}"

        # Verify provenance records
        doc_links = conn.execute(
            "SELECT topic_id, document_id, source_pages, source_chunk_ids, source_snippet FROM document_topic_links WHERE document_id = ?;",
            (doc_id,)
        ).fetchall()
        print(f"Persisted document_topic_links: {len(doc_links)}")
        assert len(doc_links) == len(selected_topics)

        sub_links = conn.execute(
            "SELECT subtopic_id, document_id, source_page FROM document_subtopic_links WHERE document_id = ?;",
            (doc_id,)
        ).fetchall()
        print(f"Persisted document_subtopic_links: {len(sub_links)}")
        if batch_result["created_subtopics_count"] > 0:
            assert len(sub_links) == batch_result["created_subtopics_count"]

        # Check daily target generation integration
        from app.database.repositories.daily_targets import DailyTargetsRepository
        dt_repo = DailyTargetsRepository(disposable_db)
        today_target = dt_repo.get_or_create_for_date(time.strftime("%Y-%m-%d"))
        print(f"Daily target for today ({today_target['target_date']}): target_count={today_target['target_count']}, tasks={len(today_target['tasks'])}")
        assert today_target["target_count"] >= 1

        results["steps"]["8_batch_approval"] = {
            "approved_topics_count": batch_result["approved_topics_count"],
            "created_subtopics_count": batch_result["created_subtopics_count"],
            "saved_topic_ids": batch_result["saved_topic_ids"],
            "verified_learning_status": "not_started",
            "document_topic_links_count": len(doc_links),
            "document_subtopic_links_count": len(sub_links),
            "daily_target_verified": True
        }

        results["overall_status"] = "PASS"
        print("\n>>> ALL 8 STEPS OF TASK 5 PASSED PERFECTLY! <<<")

    finally:
        disposable_db.close()
        shutil.rmtree(temp_dir, ignore_errors=True)

    out_file = Path("/Users/pratikpradeshi/PracticeGo/scratch/desktop_e2e_workflow_results.json")
    with open(out_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Results written to {out_file}")

if __name__ == "__main__":
    run_e2e_workflow()
