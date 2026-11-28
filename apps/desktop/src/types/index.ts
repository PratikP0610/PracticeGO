export type NavPage =
  | 'dashboard'
  | 'practice'
  | 'bank'
  | 'plan'
  | 'syllabus'
  | 'analytics'
  | 'aigen'
  | 'settings';

export type SubjectId = 'ips' | 'webdev' | 'maths';

export type DifficultyLevel = 'beginner' | 'intermediate' | 'advanced';

export type ProvenanceType =
  | 'classic'
  | 'ai_generated'
  | 'variation'
  | 'past_paper';

export type TopicStatus =
  | 'not_started'
  | 'currently_learning'
  | 'learned'
  | 'practised'
  | 'mastered'
  | 'needs_revision';

export interface SubjectMeta {
  id: SubjectId;
  name: string;
  subtitle: string;
  accentColor: string;
  progressPercent: number;
  totalQuestions: number;
  completedQuestions: number;
  accuracyPercent: number;
  currentTopic: string;
}

export interface DailyTargetTask {
  id: string;
  title: string;
  isCompleted: boolean;
}

export interface DailyTargetState {
  targetCount: number;
  completedCount: number;
  tasks: DailyTargetTask[];
}

export interface TestCase {
  id: string;
  input: string;
  expectedOutput: string;
  isHidden?: boolean;
  explanation?: string;
}

export interface Question {
  id: string;
  subjectId: SubjectId;
  title: string;
  difficulty: DifficultyLevel;
  type: 'coding' | 'mcq' | 'tracing' | 'debugging' | 'conceptual';
  topic: string;
  problemStatement: string;
  examples?: Array<{
    input: string;
    output: string;
    explanation?: string;
  }>;
  constraints?: string[];
  hints?: string[];
  starterCode?: string;
  testCases?: TestCase[];
  mcqOptions?: Array<{
    id: string;
    text: string;
  }>;
  correctOptionId?: string;
  referenceSolution?: string;
  timeComplexity?: string;
  spaceComplexity?: string;
  provenance: ProvenanceType;
  provenanceNote?: string;
  createdAt: string;
}

export interface QuestionBankItem {
  id: string;
  title: string;
  subjectId: SubjectId;
  topic: string;
  questionCount: number;
  difficulty: DifficultyLevel;
  provenance: ProvenanceType;
  completionPercent: number;
  createdAt: string;
}

export interface TopicItem {
  id: string;
  subjectId: SubjectId;
  title: string;
  status: TopicStatus;
  completedQuestions: number;
  totalQuestions: number;
  subtopics?: Array<{
    id: string;
    title: string;
    status: TopicStatus;
  }>;
}

export interface ApiQuotaStatus {
  primaryModel: string;
  secondaryModel: string;
  primaryRpmUsed: number;
  primaryRpmLimit: number;
  primaryRpdUsed: number;
  primaryRpdLimit: number;
  estimatedRemainingRequests: number;
  resetTimeUtc: string;
  isFreeTierOnly: boolean;
}

