import re
import logging
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger("practicego.syllabus_parser")

# Administrative / course boilerplate patterns that should NOT be parsed as topics
ADMIN_BOILERPLATE_PATTERNS = [
    r"^(?:course\s+)?grading(?:\s+policy|\s+scheme|\s+criteria|\s+breakdown)?\s*[:.\-–—]",
    r"^(?:office\s+hours?|contact|instructor|professor|lecturer|ta|teaching\s+assistant)\s*[:.\-–—]",
    r"^(?:attendance(?:\s+policy)?|academic\s+integrity|plagiarism|honor\s+code|late\s+policy|submission)\s*[:.\-–—]",
    r"^(?:textbook|reference\s+books?|required\s+reading|recommended\s+reading|references?)\s*[:.\-–—]",
    r"^(?:email|phone|room|zoom|slack|discord)\s*[:.\-–—]",
    r"^(?:course(?:\s+(?:code|name|id|title|outline|overview|syllabus))?|credit[s]?)\s*[:.\-–—]",
    r"^(?:course\s+)?(?:objectives?|learning\s+objectives?|outcomes?|course\s+outcomes?|intended\s+learning\s+outcomes?|co[0-9]+)\s*[:.\-–—]",
    r"^(?:evaluation(?:\s+scheme|\s+pattern)?|marks\s+distribution|exam\s+pattern|assessment(?:\s+structure|\s+scheme)?)\s*[:.\-–—]",
    r"^(?:course\s+description|about\s+the\s+course|target\s+audience)\s*[:.\-–—]",
    r"^page\s+\d+(\s+of\s+\d+)?$",
    r"^(?:thank\s+you|any\s+questions\??|q\s*&\s*a)$",
    r"^(?:disclaimer|copyright|all\s+rights\s+reserved)",
]

# Explicit prerequisite patterns (Rule 4.2: Explicit Text Proof Only)
PREREQ_PATTERNS = [
    r"^(?:prerequisite[s]?|prereq[s]?|prior\s+knowledge(?:\s+required)?|assumed\s+knowledge|entry\s+requirements?)\s*[:.\-–—]\s*(.+)$",
    r"^(?:requires?\s+(?:prior\s+)?completion\s+of|must\s+have\s+(?:previously\s+)?passed|prerequisite\s+to\s+this\s+(?:unit|module|course|topic)\s+is)\s*[:.\-–—]?\s*(.+)$",
]

# Level 1: Major Unit / Module / Part patterns
UNIT_PATTERNS = [
    r"^((?:unit|module|part|week|lecture|session))\s+([0-9]+|[ivxlcdm]+|[a-z])\s*[:.\-–—]\s*(.+)$",
    r"^((?:unit|module|part|week|lecture|session))\s+([0-9]+|[ivxlcdm]+|[a-z])$",
]

# Level 2: Chapter patterns
CHAPTER_PATTERNS = [
    r"^(chapter)\s+([0-9]+|[ivxlcdm]+|[a-z])\s*[:.\-–—]\s*(.+)$",
    r"^(chapter)\s+([0-9]+|[ivxlcdm]+|[a-z])$",
]

# Level 3: Section / Topic patterns (e.g. "1.1 Memory Hierarchy", "1. Major Topic")
TOPIC_PATTERNS = [
    r"^([0-9]+\.[0-9]+)\s*[:.\-–—]?\s*(.+)$",
    r"^([0-9]+)\.\s+([A-Z][A-Za-z0-9\s,–—\-]{2,80})$",
    r"^([IVXLCDM]+)\s*[:.\-–—]\s*(.+)$",
    r"^(?:topic|section)\s*([0-9]+)?\s*[:.\-–—]\s*(.+)$",
]

# Level 4: Subtopic bullet / letter patterns
SUBTOPIC_PATTERNS = [
    r"^([0-9]+\.[0-9]+\.[0-9]+)\s*[:.\-–—]?\s*(.+)$",
    r"^[\s]*[•\-\*\+o\>–—]\s+(.+)$",
    r"^[\s]*(?:\([a-z0-9]+\)|[a-z0-9]+\))\s*(.+)$",
]

# Inline concept list pattern (e.g. "Topics: Arrays, Vectors, Stacks, Queues")
INLINE_CONCEPTS_PATTERN = r"^(?:topics?|concepts?|coverage)\s*[:.\-–—]\s*(.+)$"

# Noise & Non-Topic Recognition Patterns
DANGLING_PATTERN = re.compile(
    r"\b(and|or|the|to|in|of|with|for|is|are|was|were|as|that|this|does|do|did|it|its|at|by|from|an|a|so|if|then|else|not|on|be|than)\s*$",
    re.IGNORECASE
)

CODE_OR_SYNTAX_PATTERN = re.compile(
    r"(\b(?:public\s+class|public\s+static|static\s+void|int\s+|float\s+|return\s+|import\s+|class\s+|void\s+)\b|[{};]|==|!=|<=|>=|[≤≥→≠±×÷≈=]|(?:\+\+)|[0-9]+\s*[\+\*\^/]|[0-9]+[A-Za-z]+|\bO\([Nn0-9\^]+\)|\[.+\]|\/)"
)

DOCUMENT_META_TITLES = re.compile(
    r"^(?:course\s+syllabus|syllabus|course\s+outline|course\s+overview|course\s+information|general\s+policies|syllabus\s+and\s+policies|course\s+policies|course\s+syllabus\s+and\s+general\s+policies|table\s+of\s+contents|general\s+information|orientation|class\s+schedule|course\s+schedule)\b",
    re.IGNORECASE
)

QUIZ_OR_EXERCISE_PATTERN = re.compile(
    r"^(?:mcq\s+)?quiz(?:\s+[0-9a-z]+)?\b|^(?:problem\s*[:.\-]|problem\s+statement|find\s+the\s+bug|trace\b|exercise\b|homework\b|a\s+competitive\s+programmer\s+submits|consider\s+two\s+algorithms)",
    re.IGNORECASE
)

SLIDE_CALLOUTS_PATTERN = re.compile(
    r"^(?:setup|the\s+data|total\s+iterations|iterations|top\s+speed|how\s+speed|key\s+takeaways?|takeaways?|conclusion|summary|recap|hello\s+learners!?|welcome\s+to|agenda(?:\s+overview)?|pseudocode|psuedocode|issue\s+[0-9]+|step\s+[0-9]+|example(?:\s+[0-9]+)?|the\s+idea|optimization\s+[0-9]+|rough\s+estimate|what\s+is\s+a\s+data\s+structure\??|1\s*ghz)$",
    re.IGNORECASE
)

PAGE_NUM_PATTERN = re.compile(r"^<?[0-9]+>?$|^page\s+[0-9]+", re.IGNORECASE)

PRONOUN_OR_CONJUNCTION_START = re.compile(
    r"^(?:we|it|its|if|as|when|suppose|consider|there|they|you|he|she|this|that|these|those|is|are|can|do|does|did|will|would|should|could)\b",
    re.IGNORECASE
)

MATH_VAR_PHRASE = re.compile(
    r"^[A-Za-z]\s+(?:iterations?|steps?|operations?|elements?|times?)\b",
    re.IGNORECASE
)

EXPLANATORY_PHRASE = re.compile(
    r"^a\s+(?:way|method|technique|manner|system)\s+of\b|\b(?:runs in|steps in|takes time|is to find|is to calculate)\b",
    re.IGNORECASE
)

def normalize_title(title: str) -> str:
    """Normalizes title for collision detection and running header identification."""
    t = re.sub(r"[^a-z0-9\s]", "", title.lower())
    return " ".join(t.split())

def parse_prerequisites(line: str) -> list[str] | None:
    """
    Parses explicit prerequisites from text.
    Returns list of prerequisite titles if matched, or None if the line does not articulate prerequisites.
    Filters out 'None', 'Nil', 'N/A' into an empty list [].
    """
    for pat in PREREQ_PATTERNS:
        m = re.match(pat, line, re.IGNORECASE)
        if m:
            raw = m.group(1).strip()
            parts = re.split(r"[,;]|\band\b", raw, flags=re.IGNORECASE)
            cleaned = []
            for p in parts:
                p_clean = p.strip().strip(". ")
                if (
                    p_clean
                    and p_clean.lower() not in (
                        "none", "nil", "n/a", "na", "none required",
                        "no prerequisite", "no prerequisites", "open to all"
                    )
                ):
                    cleaned.append(p_clean)
            return cleaned
    return None

def is_admin_boilerplate(line: str) -> bool:
    """Checks whether a line matches administrative or non-academic metadata."""
    stripped = line.strip()
    if DOCUMENT_META_TITLES.search(stripped):
        return True
    for pat in ADMIN_BOILERPLATE_PATTERNS:
        if re.search(pat, line, re.IGNORECASE):
            return True
    return False

def is_candidate_heading(
    line: str,
    line_idx: int = 0,
    lines_in_chunk: list[str] | None = None,
    page_count: int = 1,
    line_page_map: dict[str, int] | None = None
) -> bool:
    """
    Multi-factor heuristic for detecting unnumbered major headings:
    - Length between 3 and 80 characters.
    - Starts with uppercase letter or digit.
    - Does not end with terminal punctuation (., ,, ;, !).
    - Permissive of question marks only for conceptual questions (Why/What/How).
    - Not a bullet point.
    - Does not contain a colon.
    - Not a document meta title (e.g. Course Syllabus).
    - Not an equation or formula with =, [, ].
    - Not a code snippet, math formula, quiz, slide callout, or dangling sentence fragment.
    - In multi-page documents (page_count >= 3), enforces structural positioning.
    """
    stripped = line.strip()
    if len(stripped) < 3 or len(stripped) > 80:
        return False
    if ":" in stripped:
        return False
    if "=" in stripped or "[" in stripped or "]" in stripped:
        return False
    if DOCUMENT_META_TITLES.search(stripped):
        return False
    if stripped.endswith((".", ",", ";", "!")):
        return False
    if stripped.endswith("?"):
        if not re.match(r"^(?:why|what|how)\b", stripped, re.IGNORECASE):
            return False
        stripped = stripped[:-1].strip()
    if not stripped or not stripped[0].isalnum():
        return False
    if re.match(r"^[•\-\*\+o\>–—]", stripped):
        return False
    if DANGLING_PATTERN.search(stripped):
        return False
    if CODE_OR_SYNTAX_PATTERN.search(stripped):
        return False
    if QUIZ_OR_EXERCISE_PATTERN.search(stripped):
        return False
    if SLIDE_CALLOUTS_PATTERN.match(stripped):
        return False
    if PAGE_NUM_PATTERN.match(stripped):
        return False
    if PRONOUN_OR_CONJUNCTION_START.match(stripped):
        return False
    if MATH_VAR_PHRASE.match(stripped):
        return False
    if EXPLANATORY_PHRASE.search(stripped):
        return False
    if line_page_map and page_count >= 3:
        norm = " ".join(stripped.lower().split())
        if line_page_map.get(norm, 0) >= 2:
            return False

    first_letter = next((c for c in stripped if c.isalpha()), None)
    if not first_letter or first_letter.islower():
        return False

    words = stripped.split()
    if len(words) < 2 and stripped.lower() not in (
        "arrays", "recursion", "trees", "sorting", "hashing", "pointers", "complexity", "inheritance"
    ):
        return False

    # In multi-page documents/slide decks (page_count >= 3):
    # Only allow unnumbered candidate headings if near the top of the chunk (line_idx < 4)
    # or followed immediately by structural bullet points.
    if page_count >= 3 and lines_in_chunk:
        has_subsequent_bullets = any(
            any(re.match(p, l) for p in SUBTOPIC_PATTERNS)
            for l in lines_in_chunk[line_idx + 1:line_idx + 6]
        )
        if line_idx >= 4 and not has_subsequent_bullets:
            return False

    return True

class SyllabusParsingEngine:
    """
    Deterministic, document-aware grounded syllabus parsing engine for PracticeGO.
    Extracts units, chapters, topics, subtopics, and explicit prerequisites from document text/chunks.
    Strictly prohibits automatic sequential prerequisite inference.
    Filters academic slide noise, quizzes, math formulas, code snippets, and cross-page repetitive headers.
    Provides confidence scoring and uncertainty flagging for student review.
    """

    def parse_document(self, document: dict[str, Any]) -> dict[str, Any]:
        doc_id = document.get("id", "")
        subject_id = document.get("subject_id", "")
        filename = document.get("filename", "document.pdf")
        chunks = document.get("chunks", [])

        # If chunks are missing, build from extracted_text if available
        if not chunks and document.get("extracted_text"):
            chunks = [{
                "id": f"chk_{doc_id}_1",
                "page_number": 1,
                "content": document["extracted_text"]
            }]

        document_prerequisites: list[str] = []
        topics: list[dict[str, Any]] = []
        topic_map: dict[str, dict[str, Any]] = {}
        unclassified_content: list[dict[str, Any]] = []

        # 1. Document Profiling & Line Frequency Map (Pass 1)
        page_count = len(chunks)
        line_page_map: dict[str, int] = {}
        for chunk in chunks:
            seen_in_chunk: set[str] = set()
            for line in chunk.get("content", "").splitlines():
                txt = line.strip()
                if not txt:
                    continue
                norm = " ".join(txt.lower().split())
                if norm not in seen_in_chunk:
                    seen_in_chunk.add(norm)
                    line_page_map[norm] = line_page_map.get(norm, 0) + 1

        # Container state tracking (deferred instantiation)
        current_unit_info: dict[str, Any] | None = None
        current_chapter_info: dict[str, Any] | None = None
        current_topic: dict[str, Any] | None = None

        def create_staged_topic(
            title: str,
            unit_title: str | None,
            chapter_title: str | None,
            source_page: int,
            source_chunk_id: str | None,
            source_snippet: str,
            confidence_score: float = 0.95,
            is_uncertain: bool = False,
            flag_reason: str | None = None
        ) -> dict[str, Any]:
            new_top = {
                "temp_id": f"staged_top_{len(topics) + 1}",
                "title": title,
                "unit_title": unit_title,
                "chapter_title": chapter_title,
                "description": None,
                "learning_status": "not_started",
                "sort_order": len(topics) + 1,
                "explicit_prerequisites": [],
                "subtopics": [],
                "source_pages": [source_page],
                "source_chunk_ids": [source_chunk_id] if source_chunk_id else [],
                "source_snippet": source_snippet,
                "unit_source_page": current_unit_info["page"] if current_unit_info else None,
                "unit_source_chunk_id": current_unit_info["chunk_id"] if current_unit_info else None,
                "unit_source_snippet": current_unit_info["snippet"] if current_unit_info else None,
                "chapter_source_page": current_chapter_info["page"] if current_chapter_info else None,
                "chapter_source_chunk_id": current_chapter_info["chunk_id"] if current_chapter_info else None,
                "chapter_source_snippet": current_chapter_info["snippet"] if current_chapter_info else None,
                "confidence_score": confidence_score,
                "is_uncertain": is_uncertain,
                "flag_reason": flag_reason
            }
            topics.append(new_top)
            topic_map[normalize_title(title)] = new_top
            return new_top

        def elevate_container_to_topic(
            source_page: int,
            source_chunk_id: str | None,
            fallback_line: str
        ) -> dict[str, Any] | None:
            """
            Non-duplicating container promotion:
            - When Chapter is elevated: title=Chapter, unit_title=parent_unit, chapter_title=None.
            - When Unit is elevated: title=Unit, unit_title=None, chapter_title=None.
            - When neither exists: returns None (never fabricate synthetic 'General Syllabus Topics').
            """
            if current_chapter_info:
                parent_unit = current_unit_info["title"] if current_unit_info else None
                top = create_staged_topic(
                    title=current_chapter_info["title"],
                    unit_title=parent_unit,
                    chapter_title=None,
                    source_page=current_chapter_info["page"],
                    source_chunk_id=current_chapter_info["chunk_id"],
                    source_snippet=current_chapter_info["snippet"],
                    confidence_score=0.95
                )
                top["explicit_prerequisites"] = list(current_chapter_info.get("prerequisites", []))
                return top
            elif current_unit_info:
                top = create_staged_topic(
                    title=current_unit_info["title"],
                    unit_title=None,
                    chapter_title=None,
                    source_page=current_unit_info["page"],
                    source_chunk_id=current_unit_info["chunk_id"],
                    source_snippet=current_unit_info["snippet"],
                    confidence_score=0.95
                )
                top["explicit_prerequisites"] = list(current_unit_info.get("prerequisites", []))
                return top
            else:
                # No valid academic container exists to elevate. Do not fabricate generic topics.
                return None

        def find_matching_topic(candidate_title: str) -> dict[str, Any] | None:
            """Fuzzy token-overlap and substring matching to link related slide titles to canonical topics."""
            norm = normalize_title(candidate_title)
            if norm in topic_map:
                return topic_map[norm]
            cand_words = set(norm.split())
            if len(cand_words) < 2:
                return None
            for top_norm, top_obj in topic_map.items():
                top_words = set(top_norm.split())
                if cand_words.issubset(top_words) or top_words.issubset(cand_words):
                    return top_obj
                overlap = cand_words.intersection(top_words)
                if len(overlap) >= 3 or (len(overlap) >= 2 and (len(cand_words) <= 3 or len(top_words) <= 3)):
                    return top_obj
            return None

        # 2. Agenda / Outline Scan (Pass 2)
        agenda_titles: list[str] = []
        if page_count >= 2:
            for chunk in chunks[:3]:
                lines = [l.strip() for l in chunk.get("content", "").splitlines() if l.strip()]
                in_agenda = False
                skip_next = False
                for idx, l in enumerate(lines):
                    if skip_next:
                        skip_next = False
                        continue
                    if re.search(r"\bagenda(?:\s+overview)?\b|\btopics?\s+covered\b|\btable\s+of\s+contents\b", l, re.IGNORECASE):
                        in_agenda = True
                        continue
                    if in_agenda:
                        if PAGE_NUM_PATTERN.match(l) or len(l) < 3:
                            continue
                        if re.match(r"^[•\-\*\>]\s*(.+)$", l):
                            clean_item = re.match(r"^[•\-\*\>]\s*(.+)$", l).group(1).strip()
                            if len(clean_item) > 3 and clean_item.lower() != "tle":
                                agenda_titles.append(clean_item)
                        elif not DANGLING_PATTERN.search(l) and not CODE_OR_SYNTAX_PATTERN.search(l) and not QUIZ_OR_EXERCISE_PATTERN.search(l) and not SLIDE_CALLOUTS_PATTERN.match(l) and not PRONOUN_OR_CONJUNCTION_START.match(l):
                            combined = l
                            if idx + 1 < len(lines):
                                next_l = lines[idx + 1]
                                if next_l.startswith("& ") or next_l.startswith("Terms "):
                                    combined = f"{l} {next_l}"
                                    skip_next = True
                            if len(combined) > 4 and len(combined.split()) >= 2 and combined not in agenda_titles and combined.lower() != "tle":
                                agenda_titles.append(combined)
                        if len(agenda_titles) >= 8:
                            break
                if agenda_titles:
                    break

        # If agenda topics were extracted, pre-populate canonical topics
        for at in agenda_titles:
            first_chunk_id = chunks[0].get("id") if chunks else None
            create_staged_topic(
                title=at,
                unit_title=None,
                chapter_title=None,
                source_page=1,
                source_chunk_id=first_chunk_id,
                source_snippet=at,
                confidence_score=0.95,
                is_uncertain=False,
                flag_reason=None
            )

        if topics:
            current_topic = topics[0]

        # 3. Sequential Chunk & Line Extraction (Pass 3)
        for chunk in chunks:
            chunk_id = chunk.get("id")
            page_num = chunk.get("page_number", 1)
            content = chunk.get("content", "")

            lines = [l.strip() for l in content.splitlines() if l.strip()]
            page_topic_matched = False

            for line_idx, line in enumerate(lines):
                # A. Administrative boilerplate check
                if is_admin_boilerplate(line):
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Administrative course metadata / policy"
                    })
                    continue

                # B. Page number or standalone index check
                if PAGE_NUM_PATTERN.match(line):
                    continue

                # C. Quiz, Assessment & Exercise check
                if QUIZ_OR_EXERCISE_PATTERN.search(line):
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Assessment quiz / exercise item"
                    })
                    continue

                # D. Code snippet or formula syntax check
                if CODE_OR_SYNTAX_PATTERN.search(line):
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Code snippet or mathematical formula"
                    })
                    continue

                # E. Slide meta callout check
                if SLIDE_CALLOUTS_PATTERN.match(line):
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Slide presentation callout or meta label"
                    })
                    continue

                # F. Cross-page running header/footer suppression
                if page_count >= 3 and line_page_map.get(" ".join(line.lower().split()), 0) >= 2:
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Repetitive running header or slide footer"
                    })
                    continue

                # G. Explicit prerequisite statement check (Rule 4.2: Explicit Text Proof Only)
                prereqs = parse_prerequisites(line)
                if prereqs is not None:
                    if current_topic:
                        for pr in prereqs:
                            if pr not in current_topic["explicit_prerequisites"]:
                                current_topic["explicit_prerequisites"].append(pr)
                    elif current_chapter_info:
                        for pr in prereqs:
                            if pr not in current_chapter_info.setdefault("prerequisites", []):
                                current_chapter_info["prerequisites"].append(pr)
                    elif current_unit_info:
                        for pr in prereqs:
                            if pr not in current_unit_info.setdefault("prerequisites", []):
                                current_unit_info["prerequisites"].append(pr)
                    else:
                        for pr in prereqs:
                            if pr not in document_prerequisites:
                                document_prerequisites.append(pr)
                    continue

                # H. Level 1: Major Unit / Module / Part pattern check
                matched_unit = False
                for pat in UNIT_PATTERNS:
                    m = re.match(pat, line, re.IGNORECASE)
                    if m:
                        matched_unit = True
                        if len(m.groups()) == 3:
                            kind_str = m.group(1).strip()
                            unit_id_str = m.group(2).strip()
                            unit_title_str = m.group(3).strip()
                            full_unit_title = f"{kind_str} {unit_id_str}: {unit_title_str}"
                        else:
                            full_unit_title = line.strip()

                        # Deduplication check for running headers
                        if current_unit_info and normalize_title(current_unit_info["title"]) == normalize_title(full_unit_title):
                            pass
                        else:
                            current_unit_info = {
                                "title": full_unit_title,
                                "page": page_num,
                                "chunk_id": chunk_id,
                                "snippet": line[:200]
                            }
                            current_chapter_info = None
                            current_topic = None
                        break

                if matched_unit:
                    continue

                # I. Level 2: Chapter pattern check
                matched_chapter = False
                for pat in CHAPTER_PATTERNS:
                    m = re.match(pat, line, re.IGNORECASE)
                    if m:
                        matched_chapter = True
                        if len(m.groups()) == 3:
                            chap_kind = m.group(1).strip()
                            chap_id_str = m.group(2).strip()
                            chap_title_str = m.group(3).strip()
                            full_chap_title = f"{chap_kind} {chap_id_str}: {chap_title_str}"
                        else:
                            full_chap_title = line.strip()

                        # Deduplication check for running headers
                        if current_chapter_info and normalize_title(current_chapter_info["title"]) == normalize_title(full_chap_title):
                            pass
                        else:
                            current_chapter_info = {
                                "title": full_chap_title,
                                "page": page_num,
                                "chunk_id": chunk_id,
                                "snippet": line[:200]
                            }
                            current_topic = None
                        break

                if matched_chapter:
                    continue

                # J. Level 3: Section / Topic pattern check (e.g. "1.1 Memory Hierarchy")
                matched_section = False
                for pat in TOPIC_PATTERNS:
                    m = re.match(pat, line, re.IGNORECASE)
                    if m:
                        matched_section = True
                        if len(m.groups()) >= 2:
                            sec_num = m.group(1) or ""
                            sec_title = m.group(2).strip()
                            full_sec_title = f"{sec_num} {sec_title}".strip()
                        else:
                            full_sec_title = line.strip()

                        norm_sec = normalize_title(full_sec_title)

                        if norm_sec in topic_map:
                            current_topic = topic_map[norm_sec]
                            if page_num not in current_topic["source_pages"]:
                                current_topic["source_pages"].append(page_num)
                            if chunk_id and chunk_id not in current_topic["source_chunk_ids"]:
                                current_topic["source_chunk_ids"].append(chunk_id)
                        else:
                            unit_container = current_unit_info["title"] if current_unit_info else None
                            chap_container = current_chapter_info["title"] if current_chapter_info else None
                            new_sec_topic = create_staged_topic(
                                title=full_sec_title,
                                unit_title=unit_container,
                                chapter_title=chap_container,
                                source_page=page_num,
                                source_chunk_id=chunk_id,
                                source_snippet=line[:200],
                                confidence_score=0.95,
                                is_uncertain=False,
                                flag_reason=None
                            )
                            current_topic = new_sec_topic
                        break

                if matched_section:
                    continue

                # K. Inline concept list check (e.g. "Topics: Arrays, Vectors, Stacks")
                m_inline = re.match(INLINE_CONCEPTS_PATTERN, line, re.IGNORECASE)
                if m_inline:
                    concepts_raw = m_inline.group(1).strip()
                    concept_items = [c.strip().strip(". ") for c in re.split(r"[,;]", concepts_raw) if c.strip()]
                    if concept_items:
                        if not current_topic:
                            current_topic = elevate_container_to_topic(page_num, chunk_id, line)

                        if not current_topic:
                            unclassified_content.append({
                                "page_number": page_num,
                                "chunk_id": chunk_id,
                                "text_snippet": line[:150],
                                "reason": "Inline concept list appears before any academic topic or unit/chapter container is defined"
                            })
                            continue

                        for c_item in concept_items:
                            if not any(st["title"].lower() == c_item.lower() for st in current_topic["subtopics"]):
                                current_topic["subtopics"].append({
                                    "title": c_item,
                                    "raw_text": c_item,
                                    "source_page": page_num,
                                    "source_chunk_id": chunk_id,
                                    "sort_order": len(current_topic["subtopics"]) + 1
                                })
                                if page_num not in current_topic["source_pages"]:
                                    current_topic["source_pages"].append(page_num)
                                if chunk_id and chunk_id not in current_topic["source_chunk_ids"]:
                                    current_topic["source_chunk_ids"].append(chunk_id)
                        continue

                # L. Level 4: Subtopic bullet check
                matched_sub = False
                for pat in SUBTOPIC_PATTERNS:
                    m = re.match(pat, line)
                    if m:
                        matched_sub = True
                        sub_text = m.group(1).strip()

                        if not current_topic:
                            current_topic = elevate_container_to_topic(page_num, chunk_id, line)

                        if not current_topic:
                            unclassified_content.append({
                                "page_number": page_num,
                                "chunk_id": chunk_id,
                                "text_snippet": line[:150],
                                "reason": "Bullet point appears before any academic topic or unit/chapter container is defined"
                            })
                            break

                        # Filter code/formula artifacts from subtopics
                        if CODE_OR_SYNTAX_PATTERN.search(sub_text):
                            unclassified_content.append({
                                "page_number": page_num,
                                "chunk_id": chunk_id,
                                "text_snippet": line[:150],
                                "reason": "Bullet contains code or formula expression"
                            })
                            break

                        existing_st = next((st for st in current_topic["subtopics"] if st["title"].lower() == sub_text.lower()), None)
                        if existing_st:
                            if page_num not in current_topic["source_pages"]:
                                current_topic["source_pages"].append(page_num)
                            if chunk_id and chunk_id not in current_topic["source_chunk_ids"]:
                                current_topic["source_chunk_ids"].append(chunk_id)
                        else:
                            current_topic["subtopics"].append({
                                "title": sub_text,
                                "raw_text": line,
                                "source_page": page_num,
                                "source_chunk_id": chunk_id,
                                "sort_order": len(current_topic["subtopics"]) + 1
                            })
                            if page_num not in current_topic["source_pages"]:
                                current_topic["source_pages"].append(page_num)
                            if chunk_id and chunk_id not in current_topic["source_chunk_ids"]:
                                current_topic["source_chunk_ids"].append(chunk_id)
                        break

                if matched_sub:
                    continue

                # M. Unnumbered candidate heading check
                if is_candidate_heading(line, line_idx, lines, page_count, line_page_map):
                    # Check if matches an existing topic (exact or token overlap)
                    matched_top = find_matching_topic(line)
                    if matched_top:
                        current_topic = matched_top
                        if page_num not in current_topic["source_pages"]:
                            current_topic["source_pages"].append(page_num)
                        if chunk_id and chunk_id not in current_topic["source_chunk_ids"]:
                            current_topic["source_chunk_ids"].append(chunk_id)
                        page_topic_matched = True
                    elif page_count < 3 or not page_topic_matched:
                        unit_container = current_unit_info["title"] if current_unit_info else None
                        chap_container = current_chapter_info["title"] if current_chapter_info else None

                        # Check if followed by bullets
                        has_following_bullets = any(
                            any(re.match(p, l) for p in SUBTOPIC_PATTERNS)
                            for l in lines[line_idx + 1:line_idx + 6]
                        )
                        conf = 0.90 if has_following_bullets else (0.85 if line_idx < 3 else 0.65)
                        uncertain = not has_following_bullets and line_idx >= 3
                        flag_r = "Unnumbered heading without immediate subtopics; verify relevance" if uncertain else None

                        new_unnum_topic = create_staged_topic(
                            title=line.strip(),
                            unit_title=unit_container,
                            chapter_title=chap_container,
                            source_page=page_num,
                            source_chunk_id=chunk_id,
                            source_snippet=line[:200],
                            confidence_score=conf,
                            is_uncertain=uncertain,
                            flag_reason=flag_r
                        )
                        current_topic = new_unnum_topic
                        page_topic_matched = True
                    continue

                # N. Descriptive / Unclassified content
                if current_topic and not current_topic.get("description") and len(line) > 15 and len(line) < 250 and not DANGLING_PATTERN.search(line):
                    current_topic["description"] = line.strip()
                else:
                    unclassified_content.append({
                        "page_number": page_num,
                        "chunk_id": chunk_id,
                        "text_snippet": line[:150],
                        "reason": "Descriptive body text or unformatted content"
                    })

        # 4. Container Promotion Policy for single-container documents
        # If no topics were identified, but a valid Chapter or Unit was defined, promote it.
        if len(topics) == 0:
            if current_chapter_info:
                elevate_container_to_topic(1, chunks[0].get("id") if chunks else None, current_chapter_info["title"])
            elif current_unit_info:
                elevate_container_to_topic(1, chunks[0].get("id") if chunks else None, current_unit_info["title"])
            # If neither Unit nor Chapter was identified, do NOT fabricate fallback topics.
            # Honest extraction failure: return topics = [] with clear diagnostics.

        total_subtopics = sum(len(t.get("subtopics", [])) for t in topics)
        has_structure = len(topics) > 0

        diagnostic_summary = (
            f"Successfully extracted {len(topics)} topic(s) and {total_subtopics} subtopic(s)."
            if has_structure
            else "No extractable academic topics, units, or chapters were found in this document. "
                 "The document lacks discernible syllabus outline or heading hierarchy."
        )

        return {
            "document_id": doc_id,
            "subject_id": subject_id,
            "document_filename": filename,
            "total_topics_found": len(topics),
            "total_subtopics_found": total_subtopics,
            "has_extractable_structure": has_structure,
            "extraction_status": "success" if has_structure else "no_topics_found",
            "diagnostic_message": diagnostic_summary,
            "topics": topics,
            "document_prerequisites": document_prerequisites,
            "unclassified_content": unclassified_content,
            "parsed_at": datetime.now(timezone.utc).isoformat()
        }

syllabus_parsing_engine = SyllabusParsingEngine()
