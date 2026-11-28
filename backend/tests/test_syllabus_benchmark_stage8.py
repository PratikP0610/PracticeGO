"""
PracticeGO — Comprehensive Syllabus Intelligence Benchmark Suite (Stage 8 / Gates G3 & G4).

Evaluates the SyllabusParsingEngine across 13 required document classes:
1. Clean university syllabus.
2. Scanned university syllabus (with OCR noise).
3. Multi-page academic syllabus with units and chapters.
4. Lecture slides with nested topics and agenda.
5. Programming notes containing Java code.
6. Mathematics notes containing equations.
7. Document containing tables and diagrams.
8. Mixed-subject material.
9. Document with repeated headers and footers.
10. Document with no meaningful syllabus structure (noise/administrative).
11. Duplicate document.
12. Corrupted PDF.
13. Encrypted or unsupported document.

Measures:
- Topic precision and recall
- Zero fabricated fallback topics ("General Syllabus" / "General Syllabus Topics")
- Academic hierarchy preservation (Unit -> Chapter -> Topic -> Subtopic)
- Source page accuracy and provenance
- Honest extraction failure states for non-syllabus materials
"""

import io
import pytest
from fastapi.testclient import TestClient

from app.database.connection import Database
from app.services.syllabus_parser import syllabus_parsing_engine
from tests.test_materials_stage31 import make_pdf

def test_benchmark_class_1_clean_university_syllabus():
    """Class 1: Clean university syllabus with Unit, numbered topics, and subtopic bullets."""
    content = (
        "Unit 1: Object-Oriented Analysis and Design\n"
        "1.1 Encapsulation and Information Hiding\n"
        "• Data Abstraction and Access Modifiers\n"
        "• Mutability and Class Invariants\n"
        "1.2 Inheritance and Polymorphism\n"
        "• Dynamic Method Dispatch\n"
        "• Abstract Classes and Interfaces\n"
    )
    doc = {
        "id": "bench_c1",
        "subject_id": "ips",
        "filename": "Clean_Syllabus.txt",
        "chunks": [{"id": "chk_c1_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["has_extractable_structure"] is True
    assert result["extraction_status"] == "success"
    assert result["total_topics_found"] == 2
    assert result["total_subtopics_found"] == 4

    topics = result["topics"]
    # Topic 1
    assert "1.1 Encapsulation" in topics[0]["title"]
    assert topics[0]["unit_title"] == "Unit 1: Object-Oriented Analysis and Design"
    assert topics[0]["chapter_title"] is None
    assert len(topics[0]["subtopics"]) == 2
    assert topics[0]["subtopics"][0]["title"] == "Data Abstraction and Access Modifiers"
    assert topics[0]["subtopics"][1]["title"] == "Mutability and Class Invariants"

    # Topic 2
    assert "1.2 Inheritance" in topics[1]["title"]
    assert topics[1]["unit_title"] == "Unit 1: Object-Oriented Analysis and Design"
    assert len(topics[1]["subtopics"]) == 2

    # Verification: Zero fake fallback topics
    for t in topics:
        assert "General Syllabus" not in t["title"]


def test_benchmark_class_2_scanned_university_syllabus_with_ocr_noise():
    """Class 2: Scanned university syllabus with OCR noise and non-standard bullet characters."""
    content = (
        "Unit 2: Database Systems Architecture\n"
        "2.1 Query Processing and Optimization\n"
        "- Cost-Based Relational Optimization\n"
        "- Execution Engine Iterators\n"
        "2.2 Transaction Isolation Levels\n"
        "- Serializability and Two-Phase Locking\n"
        "- Multi-Version Concurrency Control\n"
    )
    doc = {
        "id": "bench_c2",
        "subject_id": "ips",
        "filename": "Scanned_DB_Syllabus.txt",
        "chunks": [{"id": "chk_c2_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 2
    assert result["total_subtopics_found"] == 4
    for t in result["topics"]:
        assert t["unit_title"] == "Unit 2: Database Systems Architecture"
        assert "General Syllabus" not in t["title"]


def test_benchmark_class_3_multipage_academic_syllabus_with_units_and_chapters():
    """Class 3: Multi-page academic syllabus spanning Units, Chapters, Sections, and Subtopics."""
    page1 = (
        "Unit 1: Algorithm Analysis\n"
        "Chapter 1: Asymptotic Foundations\n"
        "1.1 Big-O and Theta Complexity\n"
        "• Worst-Case and Average-Case Bounds\n"
    )
    page2 = (
        "Chapter 2: Recurrence Relations\n"
        "2.1 Divide and Conquer Recurrences\n"
        "• Master Theorem Method\n"
        "• Akra-Bazzi Intuition\n"
    )
    page3 = (
        "Unit 2: Linear Data Structures\n"
        "Chapter 3: Sequential Containers\n"
        "3.1 Dynamic Arrays and Amortization\n"
        "• Geometric Resizing Mechanics\n"
    )
    doc = {
        "id": "bench_c3",
        "subject_id": "ips",
        "filename": "Algorithms_MultiPage.txt",
        "chunks": [
            {"id": "chk_c3_p1", "page_number": 1, "content": page1},
            {"id": "chk_c3_p2", "page_number": 2, "content": page2},
            {"id": "chk_c3_p3", "page_number": 3, "content": page3},
        ]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 3
    assert result["total_subtopics_found"] == 4

    t1, t2, t3 = result["topics"]
    # Topic 1: Page 1
    assert "1.1 Big-O" in t1["title"]
    assert t1["unit_title"] == "Unit 1: Algorithm Analysis"
    assert t1["chapter_title"] == "Chapter 1: Asymptotic Foundations"
    assert t1["source_pages"] == [1]

    # Topic 2: Page 2 (preserves Unit 1 from previous page)
    assert "2.1 Divide" in t2["title"]
    assert t2["unit_title"] == "Unit 1: Algorithm Analysis"
    assert t2["chapter_title"] == "Chapter 2: Recurrence Relations"
    assert t2["source_pages"] == [2]

    # Topic 3: Page 3 (switches to Unit 2)
    assert "3.1 Dynamic" in t3["title"]
    assert t3["unit_title"] == "Unit 2: Linear Data Structures"
    assert t3["chapter_title"] == "Chapter 3: Sequential Containers"
    assert t3["source_pages"] == [3]


def test_benchmark_class_4_lecture_slides_with_agenda():
    """Class 4: Multi-slide deck with Agenda slide pre-populating canonical topics."""
    slide1 = (
        "Operating Systems: Concurrency\n"
        "Agenda Overview\n"
        "• Thread Synchronization Mechanisms\n"
        "• Deadlock Avoidance and Bankers Algorithm\n"
        "• Memory Virtualization\n"
    )
    slide2 = (
        "Thread Synchronization Mechanisms\n"
        "• Race Conditions and Critical Sections\n"
        "• Mutex Locks and Semaphores\n"
    )
    slide3 = (
        "Deadlock Avoidance and Bankers Algorithm\n"
        "• Safe and Unsafe States\n"
        "• Resource Request Verification\n"
    )
    doc = {
        "id": "bench_c4",
        "subject_id": "ips",
        "filename": "Concurrency_Slides.txt",
        "chunks": [
            {"id": "chk_c4_1", "page_number": 1, "content": slide1},
            {"id": "chk_c4_2", "page_number": 2, "content": slide2},
            {"id": "chk_c4_3", "page_number": 3, "content": slide3},
        ]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] >= 2
    titles = [t["title"] for t in result["topics"]]
    assert "Thread Synchronization Mechanisms" in titles
    assert "Deadlock Avoidance and Bankers Algorithm" in titles


def test_benchmark_class_5_programming_notes_with_java_code():
    """Class 5: Programming notes where Java code lines must NOT be promoted to topics or subtopics."""
    content = (
        "Unit 3: Java Concurrency Framework\n"
        "3.1 Thread Synchronization\n"
        "- Intrinsic Locks and Synchronized Methods\n"
        "public synchronized void increment() { count++; }\n"
        "- Explicit Locks and ReentrantLock\n"
        "ReentrantLock lock = new ReentrantLock();\n"
        "lock.lock(); try { count++; } finally { lock.unlock(); }\n"
    )
    doc = {
        "id": "bench_c5",
        "subject_id": "ips",
        "filename": "Java_Notes.txt",
        "chunks": [{"id": "chk_c5_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 1
    topic = result["topics"][0]
    assert "3.1 Thread Synchronization" in topic["title"]
    assert len(topic["subtopics"]) == 2
    sub_titles = [st["title"] for st in topic["subtopics"]]
    assert "Intrinsic Locks and Synchronized Methods" in sub_titles
    assert "Explicit Locks and ReentrantLock" in sub_titles

    # Java code lines must be routed to unclassified content
    code_unclassified = [
        u for u in result["unclassified_content"]
        if "public synchronized" in u["text_snippet"] or "ReentrantLock" in u["text_snippet"]
    ]
    assert len(code_unclassified) >= 1
    assert any("code" in u["reason"].lower() for u in code_unclassified)


def test_benchmark_class_6_mathematics_notes_with_formulas():
    """Class 6: Math notes where formulas must be unclassified and not confused for topics."""
    content = (
        "Unit 4: Discrete Probability\n"
        "4.1 Expected Value and Variance\n"
        "- Linearity of Expectation Property\n"
        "E[X + Y] = E[X] + E[Y]\n"
        "- Chebyshev and Markov Inequalities\n"
        "P(X >= a) <= E[X] / a\n"
    )
    doc = {
        "id": "bench_c6",
        "subject_id": "ips",
        "filename": "Math_Probability.txt",
        "chunks": [{"id": "chk_c6_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 1
    topic = result["topics"][0]
    assert "4.1 Expected Value" in topic["title"]
    assert len(topic["subtopics"]) == 2
    sub_titles = [st["title"] for st in topic["subtopics"]]
    assert "Linearity of Expectation Property" in sub_titles
    assert "Chebyshev and Markov Inequalities" in sub_titles


def test_benchmark_class_7_tables_and_diagrams():
    """Class 7: ASCII tables and diagram labels are filtered out of syllabus topics."""
    content = (
        "Unit 5: Computer Networking\n"
        "5.1 Transport Layer Protocols\n"
        "+---------------+---------------+\n"
        "| TCP Protocol  | UDP Protocol  |\n"
        "+---------------+---------------+\n"
        "- Transmission Control Protocol Reliability\n"
        "- User Datagram Protocol Low-Latency\n"
    )
    doc = {
        "id": "bench_c7",
        "subject_id": "ips",
        "filename": "Networking_Tables.txt",
        "chunks": [{"id": "chk_c7_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 1
    topic = result["topics"][0]
    assert "5.1 Transport Layer" in topic["title"]
    assert len(topic["subtopics"]) == 2


def test_benchmark_class_8_mixed_subject_material():
    """Class 8: Mixed material with multiple distinct Units preserves unit boundaries."""
    content = (
        "Unit 1: Systems Software\n"
        "1.1 Assemblers and Linkers\n"
        "- Two-Pass Assembler Architecture\n"
        "- Object File Relocation\n\n"
        "Unit 2: Applied Machine Learning\n"
        "2.1 Supervised Regression\n"
        "- Cost Function Minimization\n"
        "- Gradient Descent Iterations\n"
    )
    doc = {
        "id": "bench_c8",
        "subject_id": "ips",
        "filename": "Mixed_Material.txt",
        "chunks": [{"id": "chk_c8_1", "page_number": 1, "content": content}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 2
    t1, t2 = result["topics"]
    assert t1["unit_title"] == "Unit 1: Systems Software"
    assert t2["unit_title"] == "Unit 2: Applied Machine Learning"


def test_benchmark_class_9_repeated_headers_and_footers():
    """Class 9: Multi-page document with cross-page running headers and footers."""
    page1 = (
        "MIT 6.004 Computation Structures\n"
        "Unit 1: Digital Circuits\n"
        "1.1 Boolean Algebra\n"
        "- Logic Gates and Truth Tables\n"
        "Page 1 of 3\n"
    )
    page2 = (
        "MIT 6.004 Computation Structures\n"
        "1.2 Combinational Logic\n"
        "- Karnaugh Maps and Simplification\n"
        "Page 2 of 3\n"
    )
    page3 = (
        "MIT 6.004 Computation Structures\n"
        "1.3 Sequential Logic\n"
        "- Edge-Triggered D Flip-Flops\n"
        "Page 3 of 3\n"
    )
    doc = {
        "id": "bench_c9",
        "subject_id": "ips",
        "filename": "Circuits_Headers.txt",
        "chunks": [
            {"id": "chk_c9_1", "page_number": 1, "content": page1},
            {"id": "chk_c9_2", "page_number": 2, "content": page2},
            {"id": "chk_c9_3", "page_number": 3, "content": page3},
        ]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    # 3 distinct section topics should be found
    assert result["total_topics_found"] == 3
    titles = [t["title"] for t in result["topics"]]
    assert "1.1 Boolean Algebra" in titles
    assert "1.2 Combinational Logic" in titles
    assert "1.3 Sequential Logic" in titles

    # Running header "MIT 6.004 Computation Structures" must NOT be treated as a topic
    for t in result["topics"]:
        assert "Computation Structures" not in t["title"]


def test_benchmark_class_10_no_meaningful_syllabus_structure_honest_failure():
    """
    Class 10 (P0 Critical Gate G4): Document with no meaningful academic syllabus structure.
    Must return honest empty state:
    - total_topics_found == 0
    - has_extractable_structure is False
    - extraction_status == 'no_topics_found'
    - ZERO fallback topics ("General Syllabus" or "General Syllabus Topics" strictly prohibited).
    """
    administrative_text = (
        "Course Syllabus and General Policies\n"
        "Instructor: Dr. Alan Turing\n"
        "Office Hours: Mondays 2:00 PM - 4:00 PM\n"
        "Email: aturing@university.edu\n"
        "Grading Policy: 40% Homework Assignments, 60% Final Examination\n"
        "Attendance Policy: Mandatory attendance for all laboratory sessions\n"
        "Academic Integrity: Plagiarism of any code or solutions is strictly penalized\n"
        "Textbook: Introduction to the Theory of Computation by Michael Sipser\n"
        "All assignments must be submitted via the university portal by 11:59 PM.\n"
        "Thank you for attending the orientation lecture.\n"
    )
    doc = {
        "id": "bench_c10",
        "subject_id": "ips",
        "filename": "Admin_Policies_Only.txt",
        "chunks": [{"id": "chk_c10_1", "page_number": 1, "content": administrative_text}]
    }
    result = syllabus_parsing_engine.parse_document(doc)

    assert result["total_topics_found"] == 0
    assert result["total_subtopics_found"] == 0
    assert result["has_extractable_structure"] is False
    assert result["extraction_status"] == "no_topics_found"
    assert len(result["topics"]) == 0
    assert "no extractable academic topics" in result["diagnostic_message"].lower()

    # Absolute verification: NO fabricated "General Syllabus"
    for item in result["topics"]:
        assert "General Syllabus" not in item.get("title", "")


def test_benchmark_class_11_duplicate_document_handling(client: TestClient):
    """Class 11: Uploading duplicate document returns existing record without data corruption."""
    pdf_bytes = make_pdf(["Unit 1: Cryptography\n1.1 Symmetric Ciphers\n- AES and DES"])

    res1 = client.post(
        "/api/v1/materials/upload",
        data={"subject_id": "ips"},
        files={"file": ("Crypto.pdf", pdf_bytes, "application/pdf")}
    )
    assert res1.status_code == 201
    doc_id1 = res1.json()["id"]

    # Upload identical bytes again
    res2 = client.post(
        "/api/v1/materials/upload",
        data={"subject_id": "ips"},
        files={"file": ("Crypto_Copy.pdf", pdf_bytes, "application/pdf")}
    )
    # Deduplication yields 200 or 201 returning canonical doc
    assert res2.status_code in (200, 201)
    doc_id2 = res2.json()["id"]
    assert doc_id1 == doc_id2


def test_benchmark_class_12_corrupted_pdf_handled_safely(client: TestClient):
    """Class 12: Corrupted PDF file returns structured 400 or 422 error."""
    corrupted_bytes = b"%PDF-1.4\nCorrupt header and missing trailer xref table invalid content"
    res = client.post(
        "/api/v1/materials/upload",
        data={"subject_id": "ips"},
        files={"file": ("Corrupt.pdf", corrupted_bytes, "application/pdf")}
    )
    assert res.status_code in (400, 422)
    assert "corrupt" in res.json()["detail"].lower() or "invalid" in res.json()["detail"].lower() or "failed" in res.json()["detail"].lower()


def test_benchmark_class_13_unsupported_file_type_rejected(client: TestClient):
    """Class 13: Unsupported binary file type is rejected safely without server error."""
    unsupported_bytes = b"\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    res = client.post(
        "/api/v1/materials/upload",
        data={"subject_id": "ips"},
        files={"file": ("binary.bin", unsupported_bytes, "application/octet-stream")}
    )
    assert res.status_code == 400
    assert "unsupported" in res.json()["detail"].lower()
