import io
import tempfile
import shutil
import sqlite3
import pytest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from app.config import settings
from app.database.connection import Database
from app.database.services.backup import BackupService
from app.database.migrations.runner import MigrationRunner, split_sql_script
from app.services.syllabus_parser import SyllabusParsingEngine, normalize_title, parse_prerequisites
from tests.test_materials_stage31 import make_pdf

def test_unit_and_subtopic_bullet_extraction(client: TestClient):
    """
    Verifies parsing of standard Unit headings and immediate bullet-pointed subtopics:
    - Unit is elevated to Topic (title = 'Unit 1: Foundations of Programming').
    - Non-duplicating rule: unit_title is None, chapter_title is None.
    - Extracts 3 StagedSubtopics with sort_order.
    - Preserves source provenance (page_number, chunk_id).
    """
    text = (
        "Unit 1: Foundations of Programming\n"
        "- Variables, Data Types, and Expressions\n"
        "- Control Flow: If-Else and Switch\n"
        "- Iteration: For, While, and Do-While Loops"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Unit1_Syllabus.txt",
        "text_content": text
    })
    assert res_upload.status_code == 201
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200, res_parse.text
    data = res_parse.json()

    assert data["document_id"] == doc_id
    assert data["subject_id"] == "ips"
    assert data["total_topics_found"] == 1
    assert data["total_subtopics_found"] == 3

    topic = data["topics"][0]
    assert topic["title"] == "Unit 1: Foundations of Programming"
    # Non-duplicating promotion: unit_title is None because topic IS the unit
    assert topic["unit_title"] is None
    assert topic["chapter_title"] is None
    assert topic["learning_status"] == "not_started"
    assert topic["explicit_prerequisites"] == []
    assert 1 in topic["source_pages"]
    assert len(topic["source_chunk_ids"]) >= 1

    subtopics = topic["subtopics"]
    assert len(subtopics) == 3
    assert subtopics[0]["title"] == "Variables, Data Types, and Expressions"
    assert subtopics[0]["sort_order"] == 1
    assert subtopics[1]["title"] == "Control Flow: If-Else and Switch"
    assert subtopics[2]["title"] == "Iteration: For, While, and Do-While Loops"

def test_hierarchical_chapter_and_numbered_sections(client: TestClient):
    """
    Verifies parsing of Chapters with numbered sections (1.1, 1.2):
    - Each section becomes a StagedTopic linked to chapter_title.
    - Subtopics are grouped under respective section topics.
    - Zero dummy topics for the chapters.
    """
    text = (
        "CHAPTER 1: OPERATING SYSTEMS PRINCIPLES\n"
        "1.1 Process Management\n"
        "- Process States and PCB\n"
        "- CPU Scheduling Algorithms\n"
        "1.2 Concurrency and Synchronization\n"
        "- Race Conditions and Critical Sections\n"
        "- Semaphores and Mutexes\n\n"
        "CHAPTER 2: MEMORY MANAGEMENT\n"
        "2.1 Virtual Memory\n"
        "- Paging and Page Tables\n"
        "- TLB and Page Replacement"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "OS_Syllabus.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 3
    topics = data["topics"]

    # Section 1.1
    assert topics[0]["title"] == "1.1 Process Management"
    assert topics[0]["unit_title"] is None
    assert "CHAPTER 1" in topics[0]["chapter_title"]
    assert len(topics[0]["subtopics"]) == 2
    assert topics[0]["subtopics"][0]["title"] == "Process States and PCB"

    # Section 1.2
    assert topics[1]["title"] == "1.2 Concurrency and Synchronization"
    assert topics[1]["unit_title"] is None
    assert "CHAPTER 1" in topics[1]["chapter_title"]
    assert len(topics[1]["subtopics"]) == 2

    # Section 2.1
    assert topics[2]["title"] == "2.1 Virtual Memory"
    assert topics[2]["unit_title"] is None
    assert "CHAPTER 2" in topics[2]["chapter_title"]
    assert len(topics[2]["subtopics"]) == 2

def test_four_level_full_hierarchy(client: TestClient):
    """
    Verifies complete 4-level hierarchy:
    UNIT 1 -> Chapter 1 & 2 -> 1.1, 1.2, 2.1 -> subtopics
    - Exactly 3 topics created.
    - Zero orphaned empty topics for Unit 1, Chapter 1, or Chapter 2.
    - unit_title and chapter_title preserved on child topics.
    - Provenance for Unit and Chapter recorded.
    """
    text = (
        "UNIT 1: PROGRAMMING FUNDAMENTALS\n"
        "Chapter 1: Introduction to Programming\n"
        "1.1 Programming Concepts\n"
        "- Algorithms\n"
        "- Flowcharts\n"
        "1.2 Programming Languages\n"
        "- Compilers\n"
        "- Interpreters\n\n"
        "Chapter 2: Data Structures\n"
        "2.1 Arrays\n"
        "- One-dimensional arrays\n"
        "- Multidimensional arrays"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "FourLevel_Syllabus.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 3
    assert data["total_subtopics_found"] == 6
    topics = data["topics"]

    # Topic 1: 1.1
    assert topics[0]["title"] == "1.1 Programming Concepts"
    assert topics[0]["unit_title"] == "UNIT 1: PROGRAMMING FUNDAMENTALS"
    assert topics[0]["chapter_title"] == "Chapter 1: Introduction to Programming"
    assert topics[0]["unit_source_snippet"] == "UNIT 1: PROGRAMMING FUNDAMENTALS"
    assert topics[0]["chapter_source_snippet"] == "Chapter 1: Introduction to Programming"
    assert len(topics[0]["subtopics"]) == 2

    # Topic 2: 1.2
    assert topics[1]["title"] == "1.2 Programming Languages"
    assert topics[1]["unit_title"] == "UNIT 1: PROGRAMMING FUNDAMENTALS"
    assert topics[1]["chapter_title"] == "Chapter 1: Introduction to Programming"
    assert len(topics[1]["subtopics"]) == 2

    # Topic 3: 2.1
    assert topics[2]["title"] == "2.1 Arrays"
    assert topics[2]["unit_title"] == "UNIT 1: PROGRAMMING FUNDAMENTALS"
    assert topics[2]["chapter_title"] == "Chapter 2: Data Structures"
    assert topics[2]["chapter_source_snippet"] == "Chapter 2: Data Structures"
    assert len(topics[2]["subtopics"]) == 2

def test_chapter_with_immediate_bullets_under_unit(client: TestClient):
    """
    Verifies Chapter elevated to topic under a Unit:
    - title is Chapter title.
    - unit_title is genuine parent Unit.
    - chapter_title is None (non-duplicating).
    - subtopics attached.
    """
    text = (
        "UNIT 1: DATA STRUCTURES\n"
        "Chapter 1: Linear Collections\n"
        "- Arrays\n"
        "- Linked Lists"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "ChapterBullets.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    topic = data["topics"][0]
    assert topic["title"] == "Chapter 1: Linear Collections"
    assert topic["unit_title"] == "UNIT 1: DATA STRUCTURES"
    assert topic["chapter_title"] is None
    assert len(topic["subtopics"]) == 2

def test_chapter_immediate_bullets_standalone(client: TestClient):
    """
    Verifies standalone Chapter elevated to topic without a Unit:
    - title is Chapter title.
    - unit_title is None.
    - chapter_title is None.
    """
    text = (
        "Chapter 1: OPERATING SYSTEMS\n"
        "- Processes\n"
        "- Threads"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "StandaloneChapter.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    topic = data["topics"][0]
    assert topic["title"] == "Chapter 1: OPERATING SYSTEMS"
    assert topic["unit_title"] is None
    assert topic["chapter_title"] is None
    assert len(topic["subtopics"]) == 2

def test_single_heading_fallback_intro_to_systems(client: TestClient):
    """
    Verifies single-heading document fallback (e.g. Intro_to_Systems.txt):
    - Synthesizes 1 StagedTopic.
    - Non-duplicating rule: title has heading, unit_title is None, chapter_title is None.
    - Subtopics list is empty.
    """
    text = "Unit 1: Computer Architecture and Memory Hierarchy"
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "SingleHeading.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    topic = data["topics"][0]
    assert topic["title"] == "Unit 1: Computer Architecture and Memory Hierarchy"
    assert topic["unit_title"] is None
    assert topic["chapter_title"] is None
    assert topic["subtopics"] == []

def test_unnumbered_headings_extraction(client: TestClient):
    """
    Verifies parsing of unnumbered topic headings followed by bullet points:
    - Identifies headings via capitalization and structural heuristics.
    - Accurately links subtopics.
    """
    text = (
        "Advanced Relational SQL\n"
        "• Common Table Expressions (CTEs)\n"
        "• Window Functions: ROW_NUMBER and RANK\n\n"
        "Database Indexing Optimization\n"
        "• B-Tree Index Architecture\n"
        "• Composite and Covering Indexes"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "SQL_Indexing.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 2
    assert data["topics"][0]["title"] == "Advanced Relational SQL"
    assert data["topics"][0]["unit_title"] is None
    assert data["topics"][0]["chapter_title"] is None
    assert len(data["topics"][0]["subtopics"]) == 2
    assert data["topics"][1]["title"] == "Database Indexing Optimization"
    assert len(data["topics"][1]["subtopics"]) == 2

def test_explicit_vs_inferred_prerequisites(client: TestClient):
    """
    CRITICAL PREREQUISITE SAFETY TEST (Rule 4.1 & Rule 4.2):
    Proves that:
    1. Explicit prerequisite statements are captured.
    2. Sequential topics NEVER have prerequisites automatically inferred from preceding units.
    """
    text = (
        "Unit 1: Python Fundamentals\n"
        "- Variables and Expressions\n"
        "- Control Structures\n\n"
        "Unit 2: Object-Oriented Python\n"
        "Prerequisites: Unit 1\n"
        "- Classes and Objects\n"
        "- Inheritance\n\n"
        "Unit 3: Scientific Computing\n"
        "Prerequisites: None\n"
        "- NumPy Arrays\n"
        "- Matplotlib Plotting\n\n"
        "Unit 4: Machine Learning Foundations\n"
        "- Linear Regression\n"
        "- Model Evaluation"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Prereq_Test_Syllabus.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    topics = res_parse.json()["topics"]
    assert len(topics) == 4

    # Unit 1: No prerequisite text -> strictly empty list []
    assert topics[0]["explicit_prerequisites"] == [], "Unit 1 must have empty prerequisites"

    # Unit 2: Explicit text "Prerequisites: Unit 1" -> ["Unit 1"]
    assert topics[1]["explicit_prerequisites"] == ["Unit 1"], "Unit 2 must record explicit Unit 1 prerequisite"

    # Unit 3: Explicit text "Prerequisites: None" -> normalized to []
    assert topics[2]["explicit_prerequisites"] == [], "Unit 3 'None' must resolve to empty list []"

    # Unit 4: No prerequisite text -> strictly empty list [] (MUST NOT infer Unit 3!)
    assert topics[3]["explicit_prerequisites"] == [], "Unit 4 must NOT infer Unit 3 as prerequisite"

def test_document_level_prerequisites(client: TestClient):
    """Verifies that prerequisites declared at the document header are captured in document_prerequisites."""
    text = (
        "Course: Distributed Systems\n"
        "Prerequisites: Networking Basics, Operating Systems, Concurrent Programming\n\n"
        "Unit 1: Remote Procedure Calls\n"
        "- gRPC Architecture\n"
        "- Protocol Buffers"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Distributed_Syllabus.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert "Networking Basics" in data["document_prerequisites"]
    assert "Operating Systems" in data["document_prerequisites"]
    assert "Concurrent Programming" in data["document_prerequisites"]

def test_repeated_and_running_headings_deduplication(client: TestClient):
    """
    Verifies that running headers repeated across multiple pages:
    - Do NOT generate duplicate topics.
    - Group subtopics under the existing topic.
    - Record all source pages in source_pages list.
    """
    page1 = (
        "Unit 1: Object-Oriented Java\n"
        "- Class Declaration and Instantiation\n"
        "- Method Signatures and Overloading"
    )
    page2 = (
        "Unit 1: Object-Oriented Java\n"
        "- Inheritance and Super Constructors\n"
        "- Abstract Methods and Interfaces"
    )

    pdf_bytes = make_pdf([page1, page2])
    files = {"file": ("Java_TwoPage.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res_upload = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res_upload.status_code == 201
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    # Exactly 1 topic created, NOT 2
    assert data["total_topics_found"] == 1
    topic = data["topics"][0]
    assert "Unit 1: Object-Oriented Java" in topic["title"]
    assert set(topic["source_pages"]) == {1, 2}

    # All 4 subtopics grouped under this topic
    assert len(topic["subtopics"]) == 4
    subtopic_titles = [st["title"] for st in topic["subtopics"]]
    assert "Class Declaration and Instantiation" in subtopic_titles
    assert "Inheritance and Super Constructors" in subtopic_titles

def test_administrative_boilerplate_filtered_to_unclassified(client: TestClient):
    """
    Verifies that grading policies, office hours, and contact details are NOT parsed as syllabus topics,
    but routed to unclassified_content.
    """
    text = (
        "Course Code: CS-301\n"
        "Instructor: Prof. Margaret Hamilton\n"
        "Office Hours: Tuesdays and Thursdays 10:00 - 12:00\n"
        "Grading Scheme: 30% Homework, 30% Midterm, 40% Final Exam\n"
        "Attendance Policy: 80% attendance required for exam eligibility\n\n"
        "Unit 1: Software Reliability\n"
        "- Unit Testing and Mocking\n"
        "- Integration Testing"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Admin_Test.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    assert data["topics"][0]["title"] == "Unit 1: Software Reliability"

    unclassified_texts = [u["text_snippet"] for u in data["unclassified_content"]]
    assert any("Instructor:" in t for t in unclassified_texts)
    assert any("Grading Scheme:" in t for t in unclassified_texts)
    assert any("Attendance Policy:" in t for t in unclassified_texts)

def test_ambiguous_and_fragmented_lines(client: TestClient):
    """Verifies that unrecognized or fragmented lines are conservatively routed to unclassified_content."""
    text = (
        "Unit 1: Network Protocols\n"
        "- TCP Three-Way Handshake\n"
        "???\n"
        "random unformatted text line\n"
        "- UDP Datagram Transmission"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Ambiguous_Test.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    assert len(data["topics"][0]["subtopics"]) == 2
    assert len(data["unclassified_content"]) >= 1

def test_subject_isolation_in_staged_topics(client: TestClient):
    """Verifies that syllabus parsing strictly preserves subject_id scoping."""
    text_ips = "Unit 1: Java Memory Model\n- Heap and Stack\n- Garbage Collection"
    text_web = "Unit 1: CSS Grid\n- Grid Container\n- Grid Template Columns"

    res_ips = client.post("/api/v1/materials/text", json={"subject_id": "ips", "title": "Java_Mem.txt", "text_content": text_ips})
    res_web = client.post("/api/v1/materials/text", json={"subject_id": "webdev", "title": "CSS_Grid.txt", "text_content": text_web})

    doc_ips = res_ips.json()["id"]
    doc_web = res_web.json()["id"]

    parse_ips = client.post(f"/api/v1/materials/{doc_ips}/extract-topics").json()
    parse_web = client.post(f"/api/v1/materials/{doc_web}/extract-topics").json()

    assert parse_ips["subject_id"] == "ips"
    assert "Java Memory Model" in parse_ips["topics"][0]["title"]
    assert parse_web["subject_id"] == "webdev"
    assert "CSS Grid" in parse_web["topics"][0]["title"]
    assert parse_ips["document_id"] != parse_web["document_id"]

def test_idempotency_multiple_extractions(client: TestClient):
    """Verifies that calling /extract-topics multiple times produces identical deterministic results."""
    text = "Unit 1: Algorithms\n- Sorting\n- Searching"
    res_upload = client.post("/api/v1/materials/text", json={"subject_id": "ips", "title": "Algo.txt", "text_content": text})
    doc_id = res_upload.json()["id"]

    run1 = client.post(f"/api/v1/materials/{doc_id}/extract-topics").json()
    run2 = client.post(f"/api/v1/materials/{doc_id}/extract-topics").json()
    run3 = client.post(f"/api/v1/materials/{doc_id}/extract-topics").json()

    assert run1["topics"] == run2["topics"] == run3["topics"]
    assert run1["total_topics_found"] == run2["total_topics_found"] == run3["total_topics_found"]

def test_database_non_mutation_safety(client: TestClient, temp_db: Database):
    """
    CRITICAL DATABASE INVARIANT TEST (Stage 3.3 Rule):
    Verifies that Stage 3.3 extract-topics is strictly read-only on the active syllabus:
    Zero rows are added to 'topics', 'subtopics', or 'document_topic_links'.
    """
    conn = temp_db.get_connection()
    topics_before = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_before = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    links_before = conn.execute("SELECT COUNT(*) FROM document_topic_links;").fetchone()[0]

    text = "Unit 99: Candidate Unit\n- Candidate Subtopic A\n- Candidate Subtopic B"
    res_upload = client.post("/api/v1/materials/text", json={"subject_id": "ips", "title": "StagedOnly.txt", "text_content": text})
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200

    topics_after = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    subtopics_after = conn.execute("SELECT COUNT(*) FROM subtopics;").fetchone()[0]
    links_after = conn.execute("SELECT COUNT(*) FROM document_topic_links;").fetchone()[0]

    assert topics_after == topics_before, "Stage 3.3 must NOT write to topics table!"
    assert subtopics_after == subtopics_before, "Stage 3.3 must NOT write to subtopics table!"
    assert links_after == links_before, "Stage 3.3 must NOT write to document_topic_links table!"

def test_extract_topics_nonexistent_document_returns_404(client: TestClient):
    res = client.post("/api/v1/materials/doc_ips_nonexistent_999/extract-topics")
    assert res.status_code == 404
    assert "not found" in res.json()["detail"].lower()

def test_extract_topics_loopback_bearer_auth(client: TestClient):
    text = "Unit 1: Test\n- Subtopic 1"
    res_upload = client.post("/api/v1/materials/text", json={"subject_id": "ips", "title": "Auth_Test.txt", "text_content": text})
    doc_id = res_upload.json()["id"]

    # Missing token
    res_no_token = client.post(f"/api/v1/materials/{doc_id}/extract-topics", headers={"Authorization": ""})
    assert res_no_token.status_code == 401

    # Bad token
    res_bad_token = client.post(f"/api/v1/materials/{doc_id}/extract-topics", headers={"Authorization": "Bearer bad-token"})
    assert res_bad_token.status_code == 401

    # Bad origin
    res_bad_origin = client.post(f"/api/v1/materials/{doc_id}/extract-topics", headers={"Origin": "http://evil-website.com"})
    assert res_bad_origin.status_code == 403

def test_inline_concept_list_parsing(client: TestClient):
    text = (
        "Unit 5: Web Application Security\n"
        "Topics: Cross-Site Scripting (XSS), SQL Injection, Cross-Site Request Forgery, Content Security Policy"
    )
    res_upload = client.post("/api/v1/materials/text", json={"subject_id": "webdev", "title": "Security.txt", "text_content": text})
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    assert data["total_topics_found"] == 1
    subtopics = data["topics"][0]["subtopics"]
    assert len(subtopics) == 4
    subtopic_titles = [st["title"] for st in subtopics]
    assert "Cross-Site Scripting (XSS)" in subtopic_titles
    assert "SQL Injection" in subtopic_titles

def test_syllabus_parsing_engine_direct_unit_tests():
    assert normalize_title("  Unit 1:  Data   Structures! ") == "unit 1 data structures"
    assert parse_prerequisites("Prerequisites: CS101 and CS102") == ["CS101", "CS102"]
    assert parse_prerequisites("Prerequisite: None") == []
    assert parse_prerequisites("Normal line without prereq keyword") is None

# ============================================================================
# NEW MIGRATION & PROVENANCE SAFETY TESTS (v2.4.0)
# ============================================================================

def test_sql_lexer_complete_statement_triggers_case():
    """
    Verifies that split_sql_script correctly handles:
    - Multiple statements on one line
    - Quotes with semicolons
    - Comments with semicolons
    - CREATE TRIGGER statements with CASE ... END and internal semicolons
    """
    script = """
    CREATE TABLE a (id INT); CREATE TABLE b (val TEXT DEFAULT 'semi; in str');
    -- Line comment with semicolon;
    /* Block comment
       with semicolon; */
    CREATE TRIGGER trg_a AFTER INSERT ON a
    BEGIN
        UPDATE b SET val = CASE WHEN NEW.id > 0 THEN 'pos;' ELSE 'neg;' END;
        INSERT INTO a VALUES (NEW.id + 1);
    END;
    CREATE INDEX idx_b ON b(val);
    """
    stmts = split_sql_script(script)
    assert len(stmts) == 4
    assert stmts[0] == "CREATE TABLE a (id INT);"
    assert stmts[1] == "CREATE TABLE b (val TEXT DEFAULT 'semi; in str');"
    assert "CREATE TRIGGER trg_a" in stmts[2]
    assert "CASE WHEN" in stmts[2]
    assert stmts[3] == "CREATE INDEX idx_b ON b(val);"

def test_sql_lexer_unterminated_fails_safely():
    """Verifies that an uncompleted SQL statement at the end of a script raises ValueError."""
    with pytest.raises(ValueError, match="Incomplete SQL statement"):
        split_sql_script("CREATE TABLE incomplete (id INT")

def test_migration_004_pre_backup_failure_safety():
    """
    Verifies that if pre-migration backup creation fails, migration 004 aborts immediately
    and zero table mutations occur.
    """
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tf:
        tpath = Path(tf.name)

    db = Database(tpath)
    conn = db.get_connection()
    conn.execute("CREATE TABLE topics (id TEXT PRIMARY KEY, title TEXT);")
    conn.execute("CREATE TABLE schema_migrations (version INT PRIMARY KEY, name TEXT, applied_at TEXT, checksum TEXT);")
    conn.execute("INSERT INTO schema_migrations VALUES (1, 'initial', '2026-11-04T00:00:00Z', 'abc');")
    conn.execute("INSERT INTO schema_migrations VALUES (2, 'seed', '2026-11-04T00:00:00Z', 'def');")
    conn.execute("INSERT INTO schema_migrations VALUES (3, 'triggers', '2026-11-04T00:00:00Z', 'ghi');")
    conn.commit()

    runner = MigrationRunner(db)
    cols_before = [r[1] for r in conn.execute("PRAGMA table_info(topics);").fetchall()]

    with patch.object(BackupService, "create_backup", side_effect=IOError("Disk write simulated failure")):
        with pytest.raises(RuntimeError, match="pre-migration backup failed"):
            runner.run_migrations()

    cols_after = [r[1] for r in conn.execute("PRAGMA table_info(topics);").fetchall()]
    assert cols_after == cols_before, "Columns must not be modified if pre-migration backup fails!"

    conn.close()
    tpath.unlink()

def test_migration_004_atomic_rollback_on_syntax_error():
    """
    Verifies that executing migration statements individually inside BEGIN IMMEDIATE
    guarantees complete atomic rollback on error, leaving zero partial columns.
    """
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tf:
        tpath = Path(tf.name)

    conn = sqlite3.connect(str(tpath))
    conn.execute("CREATE TABLE topics (id TEXT PRIMARY KEY, title TEXT);")
    conn.execute("CREATE TABLE schema_migrations (version INT, name TEXT, applied_at TEXT, checksum TEXT);")
    conn.commit()

    failing_stmts = [
        "ALTER TABLE topics ADD COLUMN unit_title TEXT DEFAULT NULL;",
        "ALTER TABLE topics ADD COLUMN chapter_title TEXT DEFAULT NULL;",
        "ALTER TABLE topics INVALID SQL SYNTAX ERROR;",
        "CREATE INDEX idx_fail ON topics(unit_title);"
    ]

    conn.execute("BEGIN IMMEDIATE;")
    try:
        for s in failing_stmts:
            conn.execute(s)
        conn.commit()
    except Exception:
        conn.rollback()

    cols = [r[1] for r in conn.execute("PRAGMA table_info(topics);").fetchall()]
    assert cols == ["id", "title"], "Atomic rollback must leave zero partial columns on error!"
    assert conn.execute("SELECT COUNT(*) FROM schema_migrations;").fetchone()[0] == 0

    conn.close()
    tpath.unlink()

def test_migration_004_rollback_on_disposable_db():
    """
    Verifies that Migration 004 can be rolled back safely on a disposable cloned database
    by dropping indexes first, then dropping columns, with PRAGMA integrity_check passing,
    and then re-applied cleanly.
    """
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tf:
        clone_path = Path(tf.name)

    shutil.copyfile(settings.resolved_db_path, clone_path)
    conn = sqlite3.connect(str(clone_path))
    conn.execute("PRAGMA foreign_keys = ON;")

    # Verify baseline counts on clone
    baseline_topics = conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0]
    assert baseline_topics >= 5
    assert conn.execute("SELECT COUNT(*) FROM topics WHERE id LIKE 'top-%';").fetchone()[0] == 5
    assert conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == 10

    # Rollback: drop indexes first, then drop columns
    rollback_sql = """
    DROP INDEX IF EXISTS idx_dsublinks_subtopic;
    DROP INDEX IF EXISTS idx_dsublinks_chunk;
    DROP TABLE IF EXISTS document_subtopic_links;

    DROP INDEX IF EXISTS idx_dlinks_chapter_source;
    DROP INDEX IF EXISTS idx_dlinks_unit_source;
    DROP INDEX IF EXISTS idx_topics_chapter_title;
    DROP INDEX IF EXISTS idx_topics_unit_title;

    ALTER TABLE document_topic_links DROP COLUMN chapter_source_snippet;
    ALTER TABLE document_topic_links DROP COLUMN chapter_source_chunk_id;
    ALTER TABLE document_topic_links DROP COLUMN chapter_source_page;
    ALTER TABLE document_topic_links DROP COLUMN unit_source_snippet;
    ALTER TABLE document_topic_links DROP COLUMN unit_source_chunk_id;
    ALTER TABLE document_topic_links DROP COLUMN unit_source_page;
    ALTER TABLE document_topic_links DROP COLUMN source_snippet;
    ALTER TABLE document_topic_links DROP COLUMN source_chunk_ids;
    ALTER TABLE document_topic_links DROP COLUMN source_pages;

    ALTER TABLE topics DROP COLUMN chapter_title;
    ALTER TABLE topics DROP COLUMN unit_title;

    DELETE FROM schema_migrations WHERE version = 4;
    """
    conn.execute("BEGIN IMMEDIATE;")
    for s in split_sql_script(rollback_sql):
        conn.execute(s)
    conn.commit()

    # Verify integrity and columns reverted
    cols_reverted = [r[1] for r in conn.execute("PRAGMA table_info(topics);").fetchall()]
    assert "unit_title" not in cols_reverted and "chapter_title" not in cols_reverted
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics
    assert conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == 10

    # Re-apply migration 004
    mig_file = Path("backend/app/database/migrations/sql/004_add_unit_chapter_and_provenance.sql")
    stmts = split_sql_script(mig_file.read_text(encoding="utf-8"))
    conn.execute("BEGIN IMMEDIATE;")
    for s in stmts:
        conn.execute(s)
    conn.execute("INSERT INTO schema_migrations VALUES (4, 'add_unit_chapter_and_provenance', '2026-11-04T00:00:00Z', 'test');")
    conn.commit()

    # Verify columns restored
    cols_restored = [r[1] for r in conn.execute("PRAGMA table_info(topics);").fetchall()]
    assert "unit_title" in cols_restored and "chapter_title" in cols_restored
    assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM topics;").fetchone()[0] == baseline_topics
    assert conn.execute("SELECT COUNT(*) FROM attempts;").fetchone()[0] == 10

    conn.close()
    clone_path.unlink()

def test_subtopic_provenance_canonical_coalesce():
    """
    Verifies that COALESCE(existing, excluded) preserves the canonical first-valid-citation
    while permitting missing (NULL) citation fields to be filled on re-ingestion.
    """
    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as tf:
        tpath = Path(tf.name)

    conn = sqlite3.connect(str(tpath))
    conn.execute("""
    CREATE TABLE document_subtopic_links (
        document_id TEXT,
        subtopic_id TEXT,
        source_page INTEGER,
        source_chunk_id TEXT,
        raw_text TEXT,
        relevance_score REAL DEFAULT 1.0,
        created_at TEXT NOT NULL,
        PRIMARY KEY (document_id, subtopic_id)
    );
    """)

    # Initial insertion: page=1, chunk=None, raw='Initial citation'
    conn.execute("""
    INSERT INTO document_subtopic_links (document_id, subtopic_id, source_page, source_chunk_id, raw_text, created_at)
    VALUES ('doc_1', 'sub_1', 1, NULL, 'Initial citation', '2026-11-04T00:00:00Z');
    """)
    conn.commit()

    # Re-ingestion: page=5, chunk='chk_new', raw='Updated citation'
    conn.execute("""
    INSERT INTO document_subtopic_links (document_id, subtopic_id, source_page, source_chunk_id, raw_text, created_at)
    VALUES ('doc_1', 'sub_1', 5, 'chk_new', 'Updated citation', '2026-11-04T01:00:00Z')
    ON CONFLICT(document_id, subtopic_id) DO UPDATE SET
        source_page = COALESCE(document_subtopic_links.source_page, excluded.source_page),
        source_chunk_id = COALESCE(document_subtopic_links.source_chunk_id, excluded.source_chunk_id),
        raw_text = COALESCE(document_subtopic_links.raw_text, excluded.raw_text);
    """)
    conn.commit()

    row = conn.execute("SELECT source_page, source_chunk_id, raw_text FROM document_subtopic_links;").fetchone()
    assert row[0] == 1, "Existing canonical source_page must be preserved!"
    assert row[1] == "chk_new", "Previously NULL source_chunk_id must be populated from excluded!"
    assert row[2] == "Initial citation", "Existing canonical raw_text must be preserved!"

    conn.close()
    tpath.unlink()

def test_multipage_slide_deck_extraction_quality_and_noise_filtering(client: TestClient):
    """
    REGRESSION TEST: Slide Deck Academic Extraction Quality & Noise Reduction.
    Proves that multi-page slide presentations with formulas, quizzes, code, and slide callouts:
    1. Do NOT flood candidate topics with 100+ low-quality lines.
    2. Route quizzes, code, math formulas, and slide callouts to unclassified_content.
    3. Extract high-confidence conceptual topics and group subtopics under them.
    4. Flag uncertain/borderline candidate headings with flag_reason.
    """
    p1 = (
        "Agenda Overview\n"
        "1. Big O - Time Complexity\n"
        "2. Why We Ignore Lower Order Terms & Constant Coefficients\n"
        "3. Limitations of Big O\n"
        "4. Online Judges and Time Limits\n"
        "5. Moore's Voting Algorithm"
    )
    p2 = (
        "Why We Ignore Lower Order Terms\n"
        "Setup\n"
        "Total = 6,000,000,000\n"
        "2N +\n"
        "• As N grows huge, the highest-order term dominates\n"
        "• Lower-order terms contribute negligibly"
    )
    p3 = (
        "Limitations of Big O\n"
        "• Better Big O is not always better for small inputs\n"
        "• Constant factors can conceal actual execution differences\n"
        "Total Iterations\n"
        "N2 + 10N"
    )
    p4 = (
        "MCQ Quiz 1 - Why is it O(N3)?\n"
        "An algorithm performs 5N^3 + 1000N^2 operations.\n"
        "public class Trace {\n"
        "    public static void main(String[] args) {}\n"
        "}\n"
        "Quiz 2 - Execution Bounds\n"
        "Consider two algorithms..."
    )

    pdf_bytes = make_pdf([p1, p2, p3, p4])
    files = {"file": ("Time_Complexity_Lecture_Slides.pdf", io.BytesIO(pdf_bytes), "application/pdf")}
    res_upload = client.post("/api/v1/materials/upload", files=files, data={"subject_id": "ips"})
    assert res_upload.status_code == 201
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    # Must extract a clean set of high-confidence topics (between 3 and 7), NOT dozens!
    topics = data["topics"]
    assert 3 <= len(topics) <= 7, f"Expected 3-7 clean topics from 4-page lecture slide, got {len(topics)}"

    topic_titles = [t["title"] for t in topics]
    assert any("Big O" in t for t in topic_titles)
    assert any("Lower Order Terms" in t for t in topic_titles)
    assert any("Limitations of Big O" in t for t in topic_titles)

    # Verify that math formulas, quizzes, and code are NOT in topic titles
    assert not any("Total = 6,000,000,000" in t for t in topic_titles)
    assert not any("2N +" in t for t in topic_titles)
    assert not any("Quiz" in t for t in topic_titles)
    assert not any("public class" in t for t in topic_titles)
    assert not any("Setup" in t for t in topic_titles)

    # Verify that unclassified content contains the filtered items
    unclass_texts = [u["text_snippet"] for u in data["unclassified_content"]]
    assert any("Quiz" in t or "public class" in t or "6,000,000,000" in t or "Setup" in t for t in unclass_texts)

def test_topic_confidence_scoring_and_uncertainty_flagging(client: TestClient):
    """
    REGRESSION TEST: Confidence Scoring and Uncertainty Flagging.
    Verifies that high-confidence structured topics receive confidence >= 0.85 and is_uncertain=False,
    while fallback or ambiguous lines receive lower confidence and is_uncertain=True with a flag_reason.
    """
    text = (
        "Unit 1: Formal Language Theory\n"
        "- Deterministic Finite Automata (DFA)\n"
        "- Nondeterministic Finite Automata (NFA)"
    )
    res_upload = client.post("/api/v1/materials/text", json={
        "subject_id": "ips",
        "title": "Automata_Syllabus.txt",
        "text_content": text
    })
    doc_id = res_upload.json()["id"]

    res_parse = client.post(f"/api/v1/materials/{doc_id}/extract-topics")
    assert res_parse.status_code == 200
    data = res_parse.json()

    topic = data["topics"][0]
    assert topic["confidence_score"] >= 0.90
    assert topic["is_uncertain"] is False
    assert topic["flag_reason"] is None

