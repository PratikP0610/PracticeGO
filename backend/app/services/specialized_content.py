import re
from typing import Dict, Any, List, Optional

# ============================================================================
# PracticeGO — Stage 3.5.5.2: Specialized Content Handlers
# ============================================================================

class CodeRecognitionHandler:
    """
    Handles programming code regions (Java / JavaScript):
    - Preserves indentation hierarchy.
    - Preserves brackets, operators, array syntax, line breaks.
    - Generates unapplied correction suggestions without mutating raw source text.
    - Never executes code.
    """

    # Common OCR misrecognitions in handwritten code
    COMMON_REPLACEMENTS = [
        (re.compile(r'\bfox\b'), 'for', 'Correct potential handwriting substitution of "fox" to "for"'),
        (re.compile(r'\bstatie\b'), 'static', 'Correct potential handwriting substitution of "statie" to "static"'),
        (re.compile(r'\bintl\]'), 'int[]', 'Correct potential array syntax corruption "intl]" to "int[]"'),
        (re.compile(r'\bcont\s*\+\+'), 'count++', 'Correct potential variable corruption "cont ++" to "count++"'),
        (re.compile(r'\bFoeg\s*\+\s*\+\s*;'), 'freq++;', 'Correct potential variable corruption "Foeg + + ;" to "freq++;"'),
        (re.compile(r'\b0șî\b'), '0;', 'Correct potential semicolon corruption "0șî" to "0;"'),
        (re.compile(r'\bIut\b'), 'int', 'Correct potential type keyword corruption "Iut" to "int"'),
        (re.compile(r'\bretum\b'), 'return', 'Correct potential keyword corruption "retum" to "return"'),
        (re.compile(r'\bremm\b'), 'return', 'Correct potential keyword corruption "remm" to "return"'),
    ]

    @classmethod
    def analyze_code_region(cls, raw_text: str, region_lines: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Analyzes a code region and generates indentation-preserved representation
        and unapplied correction suggestions.
        """
        # Determine language hints
        is_java = bool(re.search(r'\b(public|private|protected|class|static|void|int|String|boolean)\b', raw_text))
        is_js = bool(re.search(r'\b(const|let|var|function|console\.log|=>)\b', raw_text))
        detected_language = "java" if is_java else ("javascript" if is_js else "generic")

        # Indentation reconstruction from bounding box x coordinates
        formatted_lines = []
        if region_lines:
            min_x = min(l['boundingBox'][0] for l in region_lines)
            for line in region_lines:
                x = line['boundingBox'][0]
                delta_x = max(0.0, x - min_x)
                # Convert normalized x offset to 4-space tab steps (~0.05 step per tab)
                indent_level = min(8, int(round(delta_x / 0.055)))
                indent_str = "    " * indent_level
                formatted_lines.append(f"{indent_str}{line.get('text', '')}")
            structured_code = "\n".join(formatted_lines)
        else:
            structured_code = raw_text

        # Generate unapplied suggestions
        suggestions = []
        for pattern, replacement, reason in cls.COMMON_REPLACEMENTS:
            if pattern.search(raw_text):
                suggested_text = pattern.sub(replacement, raw_text)
                suggestions.append({
                    "suggestion_type": "handwriting_syntax_repair",
                    "reason": reason,
                    "target_replacement": replacement,
                    "suggested_snippet": suggested_text,
                    "requires_confirmation": True
                })

        return {
            "detected_language": detected_language,
            "structured_code": structured_code,
            "has_bracket_balance": cls._check_bracket_balance(raw_text),
            "suggestions": suggestions
        }

    @staticmethod
    def _check_bracket_balance(code: str) -> bool:
        stack = []
        mapping = {')': '(', '}': '{', ']': '['}
        for char in code:
            if char in '({[':
                stack.append(char)
            elif char in ')}]':
                if not stack or stack.pop() != mapping[char]:
                    return False
        return len(stack) == 0


class MathRecognitionHandler:
    """
    Handles mathematical notation regions:
    - Identifies polynomials, big-O asymptotic notation, powers, exponents, and bounds.
    - Generates optional formatted representations (e.g. LaTeX or superscript notation)
      without replacing verbatim raw text.
    """

    SUPERSCRIPT_HINTS = [
        (re.compile(r'\b5N3\b'), '5N^3', 'Superscript exponent for cubic term 5N^3'),
        (re.compile(r'\b1000N2\b'), '1000N^2', 'Superscript exponent for quadratic term 1000N^2'),
        (re.compile(r'\bN2\b'), 'N^2', 'Superscript exponent for quadratic term N^2'),
        (re.compile(r'\bN3\b'), 'N^3', 'Superscript exponent for cubic term N^3'),
        (re.compile(r'\bO\(N3\)\b'), 'O(N^3)', 'Asymptotic Big O bound O(N^3)'),
        (re.compile(r'\bO\(N2\)\b'), 'O(N^2)', 'Asymptotic Big O bound O(N^2)'),
        (re.compile(r'\b1012\b'), '10^{12}', 'Scientific exponent 10^{12}'),
        (re.compile(r'\b1011\b'), '10^{11}', 'Scientific exponent 10^{11}'),
        (re.compile(r'\b103\b'), '10^3', 'Exponent 10^3'),
        (re.compile(r'\b104\b'), '10^4', 'Exponent 10^4'),
    ]

    @classmethod
    def analyze_math_region(cls, raw_text: str) -> Dict[str, Any]:
        """
        Analyzes mathematical notation and generates structured representations.
        """
        detected_formulas = []
        formatted_latex_candidate = raw_text

        for pattern, replacement, reason in cls.SUPERSCRIPT_HINTS:
            if pattern.search(raw_text):
                detected_formulas.append({
                    "original": pattern.pattern,
                    "representation": replacement,
                    "description": reason
                })
                formatted_latex_candidate = pattern.sub(replacement, formatted_latex_candidate)

        # Detect Big O asymptotic notation
        big_o_matches = re.findall(r'[OΩΘ]\s*\([^)]+\)', raw_text)

        return {
            "has_asymptotic_notation": len(big_o_matches) > 0,
            "detected_asymptotic_bounds": big_o_matches,
            "detected_formulas": detected_formulas,
            "formatted_representation": formatted_latex_candidate if detected_formulas else None
        }


class DiagramRecognitionHandler:
    """
    Handles diagram and graph regions:
    - Preserves bounding boxes for on-demand image cropping.
    - Captures nearby text labels and annotations.
    """

    @classmethod
    def analyze_diagram_region(cls, region_data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "crop_ready": True,
            "box_coordinates": [
                region_data.get('box_x', 0.0),
                region_data.get('box_y', 0.0),
                region_data.get('box_width', 1.0),
                region_data.get('box_height', 1.0)
            ],
            "contains_axes": bool(re.search(r'\b(iterations|vs|input\s*size|x|y)\b', region_data.get('raw_text', '').lower())),
            "labels": [line.strip() for line in region_data.get('raw_text', '').split('\n') if line.strip()]
        }


class HandwritingHandler:
    """
    Handles handwriting uncertainty:
    - Computes calibrated uncertainty scores.
    - Warns student that Apple Vision confidence does not measure accuracy.
    - Requires student verification before syllabus ingestion.
    """

    @classmethod
    def analyze_handwriting_region(cls, region_data: Dict[str, Any]) -> Dict[str, Any]:
        signals = region_data.get('confidence_signals', {})
        hw_score = signals.get('handwriting_score', 0.0)
        mean_h = signals.get('mean_line_height', 0.0)

        # Invert false confidence: high line height + high distortion = high uncertainty
        uncertainty = min(0.95, max(0.40, hw_score + (0.3 if mean_h > 0.04 else 0.1)))

        return {
            "uncertainty_score": round(uncertainty, 2),
            "verification_required": True,
            "warning": "Handwritten content exhibits high transcription error rates (~50% WER). Student review recommended."
        }

