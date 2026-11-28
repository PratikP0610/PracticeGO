-- 002_seed_initial_data.sql
-- Baseline Academic Seed Data for PracticeGO

-- 1. Initial Academic Term
INSERT OR IGNORE INTO terms (id, name, start_date, end_date, is_active, created_at)
VALUES ('term-1-fall-2026', 'Term 1 / Fall 2026', '2026-09-01', '2026-12-31', 1, '2026-11-03T00:00:00Z');

-- 2. Three Core Subject Modules
INSERT OR IGNORE INTO subjects (id, term_id, name, subtitle, accent_color, icon_name, is_coding, sort_order, created_at)
VALUES 
    ('ips', 'term-1-fall-2026', 'IPS — JAVA', 'Programming Practice', '#F1A34A', 'Code', 1, 1, '2026-11-03T00:00:00Z'),
    ('webdev', 'term-1-fall-2026', 'WEB DEVELOPMENT', 'HTML · CSS · JavaScript', '#55A8F2', 'Globe', 1, 2, '2026-11-03T00:00:00Z'),
    ('maths', 'term-1-fall-2026', 'MATHEMATICS', 'MCQ · Concepts · Problems', '#42BD86', 'Sigma', 0, 3, '2026-11-03T00:00:00Z');

-- 3. Initial Topics for IPS Java
INSERT OR IGNORE INTO topics (id, subject_id, title, description, learning_status, sort_order, created_at)
VALUES
    ('top-ips-1', 'ips', '1. Basics of Java & Factor Counting', 'Square root optimization for factors, prime numbers, scoping', 'mastered', 1, '2026-11-03T00:00:00Z'),
    ('top-ips-2', 'ips', '2. Arrays & Majority Element', 'Indexing, two-pointers, Boyer-Moore Voting Algorithm', 'currently_learning', 2, '2026-11-03T00:00:00Z'),
    ('top-ips-3', 'ips', '3. Time Complexity & Big-O Foundations', 'Asymptotic notation, dominant terms, worst/best/average case', 'not_started', 3, '2026-11-03T00:00:00Z'),
    ('top-ips-4', 'ips', '4. Nested Loops & Iteration Growth', 'Triangular execution count, logarithmic iterations', 'not_started', 4, '2026-11-03T00:00:00Z'),
    ('top-ips-5', 'ips', '5. Recursion & Complexity Estimation', 'Recurrence relations, call stack memory, base condition validation', 'not_started', 5, '2026-11-03T00:00:00Z');

-- 4. Initial Subtopics for IPS Java
INSERT OR IGNORE INTO subtopics (id, topic_id, title, learning_status, sort_order, created_at)
VALUES
    ('sub-ips-1-1', 'top-ips-1', 'Counting factors: brute force vs sqrt optimisation', 'mastered', 1, '2026-11-03T00:00:00Z'),
    ('sub-ips-1-2', 'top-ips-1', 'Prime number checking logic', 'mastered', 2, '2026-11-03T00:00:00Z'),
    ('sub-ips-2-1', 'top-ips-2', 'Array indexing & traversal bounds', 'learned', 1, '2026-11-03T00:00:00Z'),
    ('sub-ips-2-2', 'top-ips-2', 'Moore''s Voting Algorithm for Majority Element', 'currently_learning', 2, '2026-11-03T00:00:00Z');

-- 5. Topic Prerequisites
INSERT OR IGNORE INTO topic_prerequisites (topic_id, prerequisite_topic_id)
VALUES
    ('top-ips-2', 'top-ips-1'),
    ('top-ips-3', 'top-ips-2'),
    ('top-ips-4', 'top-ips-3'),
    ('top-ips-5', 'top-ips-4');

-- 6. Initial Question Banks
INSERT OR IGNORE INTO question_banks (id, subject_id, topic_id, title, difficulty, provenance, question_count, completion_percent, created_at)
VALUES
    ('bank-1', 'ips', 'top-ips-2', 'Arrays — Cumulative Set 1', 'intermediate', 'ai_generated', 20, 45.0, '2026-11-03T00:00:00Z'),
    ('bank-2', 'webdev', NULL, 'Functions & Scope Execution', 'intermediate', 'ai_generated', 20, 70.0, '2026-11-02T00:00:00Z'),
    ('bank-3', 'maths', NULL, 'Quadratic Equations & Algebraic Roots', 'advanced', 'ai_generated', 20, 85.0, '2026-11-01T00:00:00Z');

-- 7. Sample Questions
-- Q4. Majority Element (IPS)
INSERT OR IGNORE INTO questions (
    id, question_bank_id, subject_id, topic_id, subtopic_id, title, problem_statement,
    type, difficulty, starter_code, reference_solution, time_complexity, space_complexity,
    hints, explanation, examples, constraints, provenance, provenance_note, verification_status, created_at
) VALUES (
    'q-ips-4',
    'bank-1',
    'ips',
    'top-ips-2',
    'sub-ips-2-2',
    'Q4. Majority Element',
    'Given an integer array nums of size n, return the majority element.' || char(10) || char(10) || 'The majority element is the element that appears more than ⌊n / 2⌋ times. You may assume that the majority element always exists in the array.',
    'coding',
    'intermediate',
    'class Solution {' || char(10) || '    public int majorityElement(int[] nums) {' || char(10) || '        int count = 0, candidate = 0;' || char(10) || '        for (int num : nums) {' || char(10) || '            if (count == 0) candidate = num;' || char(10) || '            count += (num == candidate) ? 1 : -1;' || char(10) || '        }' || char(10) || '        return candidate;' || char(10) || '    }' || char(10) || '}',
    'class Solution {' || char(10) || '    public int majorityElement(int[] nums) {' || char(10) || '        int count = 0;' || char(10) || '        Integer candidate = null;' || char(10) || '        for (int num : nums) {' || char(10) || '            if (count == 0) candidate = num;' || char(10) || '            count += (num == candidate) ? 1 : -1;' || char(10) || '        }' || char(10) || '        return candidate;' || char(10) || '    }' || char(10) || '}',
    'O(n)',
    'O(1)',
    '["Could you solve the problem in linear time and in O(1) space?", "Consider Boyer-Moore Voting Algorithm: maintain a candidate and a counter."]',
    'Boyer-Moore Voting Algorithm maintains a running candidate and counter. Equal elements increment the counter; unequal decrement.',
    '[{"input": "nums = [3, 2, 3]", "output": "3", "explanation": "3 appears 2 times (> 3/2)."}, {"input": "nums = [2, 2, 1, 1, 1, 2, 2]", "output": "2", "explanation": "2 appears 4 times (> 7/2)."}]',
    '["n == nums.length", "1 <= n <= 5 * 10^4", "-10^9 <= nums[i] <= 10^9"]',
    'classic',
    'LeetCode 169 / Boyer-Moore Voting Algorithm (Covered in IPS Lecture Notes)',
    'verified',
    '2026-11-03T00:00:00Z'
);

-- Test cases for Q4
INSERT OR IGNORE INTO test_cases (id, question_id, input, expected_output, is_hidden, sort_order)
VALUES
    ('tc-ips-4-1', 'q-ips-4', 'nums = [3, 2, 3]', '3', 0, 1),
    ('tc-ips-4-2', 'q-ips-4', 'nums = [2, 2, 1, 1, 2, 2]', '2', 0, 2),
    ('tc-ips-4-3', 'q-ips-4', 'nums = [1]', '1', 0, 3);

-- Q7. Quadratic Equations MCQ (Maths)
INSERT OR IGNORE INTO questions (
    id, question_bank_id, subject_id, topic_id, subtopic_id, title, problem_statement,
    type, difficulty, correct_option_id, mcq_options, explanation, provenance, verification_status, created_at
) VALUES (
    'q-math-7',
    'bank-3',
    'maths',
    NULL,
    NULL,
    'Q7. Roots of Quadratic Equation',
    'If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:',
    'mcq',
    'intermediate',
    'B',
    '[{"id": "A", "text": "11"}, {"id": "B", "text": "13"}, {"id": "C", "text": "15"}, {"id": "D", "text": "17"}]',
    'Sum of roots α + β = 5. Product αβ = 6. α² + β² = (α + β)² - 2αβ = 25 - 12 = 13. Correct option is B.',
    'classic',
    'verified',
    '2026-11-03T00:00:00Z'
);

-- 8. Daily Target for Today
INSERT OR IGNORE INTO daily_targets (id, target_date, target_count, completed_count, created_at)
VALUES ('target-today', '2026-11-03', 20, 12, '2026-11-03T00:00:00Z');

INSERT OR IGNORE INTO daily_target_tasks (id, daily_target_id, title, is_completed, sort_order)
VALUES
    ('dtask-1', 'target-today', 'Solve 10 questions', 1, 1),
    ('dtask-2', 'target-today', 'Review 2 mistakes', 0, 2),
    ('dtask-3', 'target-today', 'Generate tomorrow''s set', 0, 3);

-- 9. Motivational Quotes Library
INSERT OR IGNORE INTO quotes (id, text, author, tag, is_active)
VALUES
    ('q1', 'Discipline in practice turns effort into skill.', 'PracticeGO Philosophy', 'MASTERY', 1),
    ('q2', 'Premature optimization is the root of all evil.', 'Donald Knuth', 'OPTIMIZATION', 1),
    ('q3', 'First, solve the problem. Then, write the code.', 'John Johnson', 'PROBLEM SOLVING', 1),
    ('q4', 'Simplicity is prerequisite for reliability.', 'Edsger W. Dijkstra', 'SYSTEM DESIGN', 1),
    ('q5', 'Mathematics is the art of giving the same name to different things.', 'Henri Poincaré', 'MATHEMATICS', 1),
    ('q6', 'Make it work, make it right, make it fast.', 'Kent Beck', 'ENGINEERING', 1),
    ('q7', 'An algorithm must be seen to be believed.', 'Donald Knuth', 'ALGORITHMS', 1),
    ('q8', 'The only way to learn a new programming language is by writing programs in it.', 'Dennis Ritchie', 'PRACTICE', 1),
    ('q9', 'It is not knowledge, but the act of learning, which grants the greatest enjoyment.', 'Carl Friedrich Gauss', 'LEARNING', 1),
    ('q10', 'Good judgment comes from experience, and experience comes from bad judgment.', 'Fred Brooks', 'GROWTH', 1);

-- 10. Initial Application Settings
INSERT OR IGNORE INTO app_settings (key, value, updated_at)
VALUES
    ('FREE_TIER_ONLY', 'true', '2026-11-03T00:00:00Z'),
    ('PRIMARY_MODEL', 'gemini-3.8-flash', '2026-11-03T00:00:00Z'),
    ('SECONDARY_MODEL', 'gemini-3.5-flash-lite', '2026-11-03T00:00:00Z'),
    ('DAILY_RPD_LIMIT', '20', '2026-11-03T00:00:00Z'),
    ('KEYCHAIN_CONFIGURED', 'false', '2026-11-03T00:00:00Z');

