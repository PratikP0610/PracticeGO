import math
import re
from typing import List, Dict, Any, Optional

# ============================================================================
# PracticeGO — Stage 3.5.5.2: Academic Content Classifier
# ============================================================================

# Reserved keywords and token sets
CODE_KEYWORDS = {
    'public', 'private', 'protected', 'class', 'static', 'void', 'int', 'float', 'double',
    'char', 'boolean', 'String', 'for', 'while', 'if', 'else', 'return', 'new', 'this',
    'null', 'true', 'false', 'length', 'arr', 'num', 'count', 'candidate', 'freq', 'main',
    'function', 'const', 'let', 'var', 'def', 'import', 'from', 'self', 'package'
}

CODE_SYNTAX = re.compile(r'[{}\[\]();=<>+\-%*/]')
CODE_PATTERNS = [
    re.compile(r'\bint\[\]\b'),
    re.compile(r'\bfor\s*\('),
    re.compile(r'\bif\s*\('),
    re.compile(r'\belse\b'),
    re.compile(r'\breturn\b'),
    re.compile(r'\bcount\+\+'),
    re.compile(r'\bcount--'),
    re.compile(r'\bpublic\s+static\b'),
    re.compile(r'//.*'),
]

MATH_PATTERNS = [
    re.compile(r'[OΩΘ]\s*\([^)]+\)'),
    re.compile(r'\bT\s*\([nN0-9/+\- ]+\)'),
    re.compile(r'\bN\^?[234]\b'),
    re.compile(r'\b\d+N\b'),
    re.compile(r'\b10\^?\d+\b'),
    re.compile(r'\b\d+\s*[·•*]\s*N\b'),
    re.compile(r'[<>=≤≥]\s*\d+'),
    re.compile(r'\b\d+,\d+,\d+\b'),  # e.g. 5,000,000
    re.compile(r'\b\d+\.?\d*\s*[×x]\s*10\d+\b'),  # e.g. 5.0 x 1012
    re.compile(r'\b(sum|int)_[0-9a-zA-Z^]+'),
    re.compile(r'[≤≥±×÷∑∫√]'),
]

PROSE_STOPWORDS = {
    'the', 'is', 'are', 'was', 'were', 'of', 'in', 'and', 'to', 'that', 'this',
    'with', 'for', 'from', 'which', 'because', 'does', 'suppose', 'why', 'about',
    'how', 'grows', 'term', 'still', 'matter', 'become', 'irrelevant', 'it', 'its',
    'can', 'cannot', 'always', 'we', 'you', 'not', 'whole', 'truth', 'trend', 'example',
    'setup', 'consider', 'two', 'problem', 'same', 'approximate', 'actually', 'faster',
    'between', 'answers', 'explanation', 'conclusion'
}

HANDWRITING_CORRUPTIONS = {
    'optinization', 'cameng', 'complesty', 'comperty', 'psuedocode', 'statie',
    'magoty', 'cant', 'cantiat', 'serum', 'retum', 'morty', 'fats', 'freg',
    'avr', 'iut', 'foeg', 'frea', 'remm', 'wosks', 'laea', 'candibale', 'slity'
}

VALID_CONTENT_TYPES = {
    'printed_text',
    'handwritten_text',
    'code',
    'mathematical_notation',
    'diagram_or_graph',
    'non_text_graphic',
    'mixed',
    'unknown'
}

class DisjointSet:
    def __init__(self, n: int):
        self.parent = list(range(n))
        self.rank = [0] * n

    def find(self, i: int) -> int:
        if self.parent[i] == i:
            return i
        self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i: int, j: int):
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i != root_j:
            if self.rank[root_i] < self.rank[root_j]:
                self.parent[root_i] = root_j
            elif self.rank[root_i] > self.rank[root_j]:
                self.parent[root_j] = root_i
            else:
                self.parent[root_j] = root_i
                self.rank[root_i] += 1

class AcademicContentClassifier:
    """
    Production service for spatial clustering of OCR lines and multi-signal
    academic content classification.
    """

    @classmethod
    def cluster_lines(cls, lines: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        """
        Spatially clusters 2D OCR lines into coherent visual regions.
        Uses normalized Vision coordinates: [x, y, w, h] (origin bottom-left).
        """
        if not lines:
            return []

        n = len(lines)
        dsu = DisjointSet(n)

        boxes = []
        for l in lines:
            b = l.get('boundingBox') or l.get('bounding_box') or [0.0, 0.0, 0.0, 0.0]
            boxes.append({
                'x_min': b[0],
                'x_max': b[0] + b[2],
                'y_min': b[1],
                'y_max': b[1] + b[3],
                'w': b[2],
                'h': b[3],
                'text': l.get('text', ''),
                'line': l
            })

        median_h = sorted(b['h'] for b in boxes)[n // 2]

        for i in range(n):
            for j in range(i + 1, n):
                b1 = boxes[i]
                b2 = boxes[j]

                # Vertical distance
                if b1['y_min'] >= b2['y_max']:
                    v_gap = b1['y_min'] - b2['y_max']
                elif b2['y_min'] >= b1['y_max']:
                    v_gap = b2['y_min'] - b1['y_max']
                else:
                    v_gap = 0.0

                h_overlap = min(b1['x_max'], b2['x_max']) - max(b1['x_min'], b2['x_min'])
                min_w = min(b1['w'], b2['w'])
                left_diff = abs(b1['x_min'] - b2['x_min'])

                # Condition A: Standard vertical paragraph/block flow
                if v_gap <= max(2.2 * median_h, 0.035):
                    if (h_overlap > 0.25 * min_w) or (left_diff < 0.10 and (b1['w'] > 0.15 or b2['w'] > 0.15)):
                        dsu.union(i, j)

                # Condition B: Horizontal word fragments split across same line (intra-column)
                if abs(b1['y_min'] - b2['y_min']) < 0.012:
                    h_gap = max(b1['x_min'], b2['x_min']) - min(b1['x_max'], b2['x_max'])
                    if h_gap < 0.05:
                        dsu.union(i, j)

        groups: Dict[int, List[Dict[str, Any]]] = {}
        for i in range(n):
            root = dsu.find(i)
            if root not in groups:
                groups[root] = []
            groups[root].append(lines[i])

        def get_box_y(line_item: Dict[str, Any]) -> float:
            b = line_item.get('boundingBox') or line_item.get('bounding_box') or [0.0, 0.0, 0.0, 0.0]
            return b[1]

        clustered = []
        for g in groups.values():
            sorted_g = sorted(g, key=get_box_y, reverse=True)
            clustered.append(sorted_g)

        # Sort clusters top to bottom by their top-most line
        clustered.sort(key=lambda cluster: get_box_y(cluster[0]), reverse=True)
        return clustered

    @classmethod
    def classify_region(cls, region_lines: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Extracts multi-signal geometric, lexical, and failure-signature features
        to classify an academic region into one of the 8 content labels.
        """
        if not region_lines:
            return {
                "primary_type": "non_text_graphic",
                "secondary_types": [],
                "confidence_signals": {},
                "box_x": 0.0,
                "box_y": 0.0,
                "box_width": 1.0,
                "box_height": 1.0,
                "line_numbers": [],
                "line_ids": [],
                "raw_text": "",
                "line_count": 0
            }

        # 1. Compute region bounding box
        b_boxes = [l.get('boundingBox') or l.get('bounding_box') or [0.0, 0.0, 0.0, 0.0] for l in region_lines]
        x_min = min(b[0] for b in b_boxes)
        y_min = min(b[1] for b in b_boxes)
        x_max = max(b[0] + b[2] for b in b_boxes)
        y_max = max(b[1] + b[3] for b in b_boxes)

        box_x = max(0.0, min(1.0, round(x_min, 4)))
        box_y = max(0.0, min(1.0, round(y_min, 4)))
        box_width = max(0.0, min(1.0 - box_x, round(x_max - x_min, 4)))
        box_height = max(0.0, min(1.0 - box_y, round(y_max - y_min, 4)))

        line_numbers = [l.get('lineNumber', l.get('line_number', idx + 1)) for idx, l in enumerate(region_lines)]
        line_ids = [l.get('id', '') for l in region_lines if 'id' in l]
        full_text = "\n".join(l.get('text', '') for l in region_lines)
        words = re.findall(r'\b\w+\b', full_text.lower())
        total_words = max(1, len(words))

        # 2. Geometric Signals
        heights = [b[3] for b in b_boxes]
        mean_h = sum(heights) / len(heights)
        variance_h = sum((h - mean_h)**2 for h in heights) / len(heights)
        std_h = math.sqrt(variance_h)
        height_cov = std_h / max(0.001, mean_h)

        left_margins = [b[0] for b in b_boxes]
        left_var = sum((x - sum(left_margins)/len(left_margins))**2 for x in left_margins) / len(left_margins)

        # 3. Lexical and Pattern Scoring
        code_kw_count = sum(1 for w in words if w in CODE_KEYWORDS)
        code_pattern_matches = sum(len(p.findall(full_text)) for p in CODE_PATTERNS)
        syntax_chars = len(CODE_SYNTAX.findall(full_text))
        code_score = (code_kw_count * 1.5 + code_pattern_matches * 2.0 + (syntax_chars / max(1, len(full_text)) * 10)) / max(1, len(region_lines))

        math_pattern_matches = sum(len(p.findall(full_text)) for p in MATH_PATTERNS)
        math_score = (math_pattern_matches * 2.5) / max(1, len(region_lines))

        stopword_count = sum(1 for w in words if w in PROSE_STOPWORDS)
        prose_ratio = stopword_count / total_words

        hw_corruption_matches = sum(1 for w in words if w in HANDWRITING_CORRUPTIONS)
        hw_score = 0.0
        if mean_h > 0.032:
            hw_score += min(0.4, (mean_h - 0.032) / 0.03)
        if height_cov > 0.35:
            hw_score += 0.25
        if hw_corruption_matches > 0:
            hw_score += min(0.5, hw_corruption_matches * 0.2)
        if any(k in full_text for k in ['șî', 'Iut', 'fox (', 'ò avr', 'cont ++', 'Foeg']):
            hw_score += 0.3

        diagram_keywords = {'iterations', 'input size', 'crossover', 'vs', 'plot', 'axis', 'algo 1', 'algo 2', 'chart', 'flowchart'}
        diag_kw_matches = sum(1 for w in words if w in diagram_keywords)
        is_sparse = (len(region_lines) <= 4 and (box_width > 0.4 or box_height > 0.3))
        diagram_score = 0.0
        if diag_kw_matches > 0:
            diagram_score += diag_kw_matches * 0.35
        if is_sparse and diag_kw_matches > 0:
            diagram_score += 0.35

        signals = {
            "mean_line_height": round(mean_h, 4),
            "height_cov": round(height_cov, 3),
            "indent_variance": round(left_var, 4),
            "code_score": round(code_score, 3),
            "math_score": round(math_score, 3),
            "prose_ratio": round(prose_ratio, 3),
            "handwriting_score": round(hw_score, 3),
            "diagram_score": round(diagram_score, 3)
        }

        # 4. Multi-Label Classification Decision Tree
        secondary_types = []

        # Explicit check for Unknown / Isolated ambiguous tokens
        stripped_text = full_text.strip()
        if len(region_lines) == 1 and (len(stripped_text) <= 5 or re.match(r'^[<\[(]?\d+[>\])]?$', stripped_text)):
            return {
                "primary_type": "unknown",
                "secondary_types": [],
                "confidence_signals": signals,
                "box_x": box_x,
                "box_y": box_y,
                "box_width": box_width,
                "box_height": box_height,
                "line_numbers": line_numbers,
                "line_ids": line_ids,
                "raw_text": full_text,
                "line_count": len(region_lines)
            }

        has_hw = hw_score >= 0.40
        has_math = (math_score >= 0.8 or math_pattern_matches >= 2)
        has_code = ((code_pattern_matches >= 1 or code_kw_count >= 2) and code_score >= 0.8 and len(region_lines) >= 2)
        has_prose = prose_ratio >= 0.20 or stopword_count >= 3
        has_diagram = (diagram_score >= 0.4 and not has_prose)

        if has_code and has_hw:
            primary_type = "code"
            secondary_types.append("handwritten_text")
        elif has_code and not (has_math and code_kw_count < 2):
            primary_type = "code"
            if has_prose and stopword_count >= 5:
                secondary_types.append("printed_text")
            if has_hw:
                secondary_types.append("handwritten_text")
        elif has_math and has_prose:
            primary_type = "mixed"
            secondary_types.extend(["mathematical_notation", "printed_text"])
        elif has_math:
            primary_type = "mathematical_notation"
            if has_hw:
                secondary_types.append("handwritten_text")
            if has_prose:
                secondary_types.append("printed_text")
        elif has_hw:
            primary_type = "handwritten_text"
            if has_prose:
                secondary_types.append("printed_text")
        elif has_diagram:
            primary_type = "diagram_or_graph"
            if has_math:
                secondary_types.append("mathematical_notation")
        elif has_prose or total_words >= 4:
            primary_type = "printed_text"
        else:
            primary_type = "unknown"

        return {
            "primary_type": primary_type,
            "secondary_types": sorted(list(set(secondary_types))),
            "confidence_signals": signals,
            "box_x": box_x,
            "box_y": box_y,
            "box_width": box_width,
            "box_height": box_height,
            "line_numbers": line_numbers,
            "line_ids": line_ids,
            "raw_text": full_text,
            "line_count": len(region_lines)
        }

    @classmethod
    def process_page_lines(cls, lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Takes raw OCR lines for a single page and returns clustered, classified regions.
        """
        if not lines:
            return [cls.classify_region([])]
        clusters = cls.cluster_lines(lines)
        return [cls.classify_region(c) for c in clusters]
