import { SubjectMeta, DailyTargetState, QuestionBankItem, TopicItem, Question, ApiQuotaStatus } from '../types';

export const INITIAL_SUBJECTS: SubjectMeta[] = [
  {
    id: 'ips',
    name: 'IPS — JAVA',
    subtitle: 'Programming Practice',
    accentColor: '#F1A34A',
    progressPercent: 68,
    totalQuestions: 230,
    completedQuestions: 156,
    accuracyPercent: 82,
    currentTopic: 'Arrays & Moore\'s Voting Algorithm'
  },
  {
    id: 'webdev',
    name: 'WEB DEVELOPMENT',
    subtitle: 'HTML · CSS · JavaScript',
    accentColor: '#55A8F2',
    progressPercent: 76,
    totalQuestions: 180,
    completedQuestions: 137,
    accuracyPercent: 76,
    currentTopic: 'Closures & Asynchronous Event Loop'
  },
  {
    id: 'maths',
    name: 'MATHEMATICS',
    subtitle: 'MCQ · Concepts · Problems',
    accentColor: '#42BD86',
    progressPercent: 83,
    totalQuestions: 320,
    completedQuestions: 265,
    accuracyPercent: 75,
    currentTopic: 'Quadratic Equations & Roots'
  }
];

export const INITIAL_DAILY_TARGET: DailyTargetState = {
  targetCount: 20,
  completedCount: 12,
  tasks: [
    { id: 't1', title: 'Solve 10 questions', isCompleted: true },
    { id: 't2', title: 'Review 2 mistakes', isCompleted: false },
    { id: 't3', title: 'Generate tomorrow\'s set', isCompleted: false }
  ]
};

export const INITIAL_QUESTION_BANKS: QuestionBankItem[] = [
  {
    id: 'bank-1',
    title: 'Arrays — Cumulative Set 1',
    subjectId: 'ips',
    topic: 'Arrays & Indexing',
    questionCount: 20,
    difficulty: 'intermediate',
    provenance: 'ai_generated',
    completionPercent: 45,
    createdAt: '2026-11-03'
  },
  {
    id: 'bank-2',
    title: 'Functions & Scope Execution',
    subjectId: 'webdev',
    topic: 'Functions & Closure',
    questionCount: 20,
    difficulty: 'intermediate',
    provenance: 'ai_generated',
    completionPercent: 70,
    createdAt: '2026-11-02'
  },
  {
    id: 'bank-3',
    title: 'Quadratic Equations & Algebraic Roots',
    subjectId: 'maths',
    topic: 'Algebra & Quadratics',
    questionCount: 20,
    difficulty: 'advanced',
    provenance: 'ai_generated',
    completionPercent: 85,
    createdAt: '2026-11-01'
  }
];

export const INITIAL_TOPICS_IPS: TopicItem[] = [
  {
    id: 'top-1',
    subjectId: 'ips',
    title: '1. Basics of Java & Factor Counting',
    status: 'mastered',
    completedQuestions: 6,
    totalQuestions: 6,
    subtopics: [
      { id: 's1', title: 'Counting factors: brute force vs sqrt optimisation', status: 'mastered' },
      { id: 's2', title: 'Prime number checking logic', status: 'mastered' }
    ]
  },
  {
    id: 'top-2',
    subjectId: 'ips',
    title: '2. Arrays & Majority Element',
    status: 'currently_learning',
    completedQuestions: 4,
    totalQuestions: 6,
    subtopics: [
      { id: 's3', title: 'Array indexing & traversal bounds', status: 'learned' },
      { id: 's4', title: 'Moore\'s Voting Algorithm for Majority Element', status: 'currently_learning' }
    ]
  },
  {
    id: 'top-3',
    subjectId: 'ips',
    title: '3. Time Complexity & Big-O Foundations',
    status: 'not_started',
    completedQuestions: 0,
    totalQuestions: 5,
    subtopics: [
      { id: 's5', title: 'Dominant vs lower order terms', status: 'not_started' },
      { id: 's6', title: 'Asymptotic growth vs actual runtime', status: 'not_started' }
    ]
  },
  {
    id: 'top-4',
    subjectId: 'ips',
    title: '4. Nested Loops & Iteration Growth',
    status: 'not_started',
    completedQuestions: 0,
    totalQuestions: 5,
    subtopics: [
      { id: 's7', title: 'Triangular iteration counts', status: 'not_started' },
      { id: 's8', title: 'Logarithmic loop step progression', status: 'not_started' }
    ]
  },
  {
    id: 'top-5',
    subjectId: 'ips',
    title: '5. Recursion & Complexity Estimation',
    status: 'not_started',
    completedQuestions: 0,
    totalQuestions: 4,
    subtopics: [
      { id: 's9', title: 'Recursive call stacks and space complexity', status: 'not_started' }
    ]
  }
];

export const SAMPLE_JAVA_QUESTION: Question = {
  id: 'q-ips-4',
  subjectId: 'ips',
  title: 'Q4. Majority Element',
  difficulty: 'intermediate',
  type: 'coding',
  topic: 'Arrays',
  problemStatement: 'Given an integer array nums of size n, return the majority element.\n\nThe majority element is the element that appears more than ⌊n / 2⌋ times. You may assume that the majority element always exists in the array.',
  examples: [
    {
      input: 'nums = [3, 2, 3]',
      output: '3',
      explanation: '3 appears 2 times (> 3/2).'
    },
    {
      input: 'nums = [2, 2, 1, 1, 1, 2, 2]',
      output: '2',
      explanation: '2 appears 4 times (> 7/2).'
    }
  ],
  constraints: [
    'n == nums.length',
    '1 <= n <= 5 * 10^4',
    '-10^9 <= nums[i] <= 10^9'
  ],
  hints: [
    'Could you solve the problem in linear time and in O(1) space?',
    'Consider Boyer-Moore Voting Algorithm: maintain a candidate and a counter.'
  ],
  starterCode: `class Solution {
    public int majorityElement(int[] nums) {
        int count = 0, candidate = 0;
        
        for (int num : nums) {
            if (count == 0) candidate = num;
            count += (num == candidate) ? 1 : -1;
        }
        
        return candidate;
    }
}`,
  testCases: [
    { id: 'tc1', input: 'nums = [3, 2, 3]', expectedOutput: '3' },
    { id: 'tc2', input: 'nums = [2, 2, 1, 1, 2, 2]', expectedOutput: '2' },
    { id: 'tc3', input: 'nums = [1]', expectedOutput: '1' }
  ],
  referenceSolution: `class Solution {
    public int majorityElement(int[] nums) {
        int count = 0;
        Integer candidate = null;

        for (int num : nums) {
            if (count == 0) {
                candidate = num;
            }
            count += (num == candidate) ? 1 : -1;
        }

        return candidate;
    }
}`,
  timeComplexity: 'O(n)',
  spaceComplexity: 'O(1)',
  provenance: 'classic',
  provenanceNote: 'LeetCode 169 / Boyer-Moore Voting Algorithm (Covered in IPS Lecture Notes)',
  createdAt: '2026-11-03'
};

export const SAMPLE_MATH_QUESTION: Question = {
  id: 'q-math-7',
  subjectId: 'maths',
  title: 'Q7. Roots of Quadratic Equation',
  difficulty: 'intermediate',
  type: 'mcq',
  topic: 'Quadratic Equations',
  problemStatement: 'If the roots of the quadratic equation x² - 5x + 6 = 0 are α and β, then α² + β² equals:',
  mcqOptions: [
    { id: 'A', text: '11' },
    { id: 'B', text: '13' },
    { id: 'C', text: '15' },
    { id: 'D', text: '17' }
  ],
  correctOptionId: 'B',
  referenceSolution: `For quadratic equation ax² + bx + c = 0:
Here a = 1, b = -5, c = 6.
Sum of roots: α + β = -b/a = 5
Product of roots: αβ = c/a = 6
We know that: α² + β² = (α + β)² - 2αβ
α² + β² = (5)² - 2(6) = 25 - 12 = 13.
Therefore, the correct option is B (13).`,
  provenance: 'classic',
  createdAt: '2026-11-03'
};

export const INITIAL_QUOTA_STATUS: ApiQuotaStatus = {
  primaryModel: 'gemini-3.8-flash',
  secondaryModel: 'gemini-3.5-flash-lite',
  primaryRpmUsed: 0,
  primaryRpmLimit: 5,
  primaryRpdUsed: 0,
  primaryRpdLimit: 20,
  estimatedRemainingRequests: 20,
  resetTimeUtc: '08:00 UTC (Midnight Pacific)',
  isFreeTierOnly: true
};

