export interface Quote {
  id: string;
  text: string;
  author: string;
  tag?: string;
}

export const QUOTE_LIBRARY: Quote[] = [
  {
    id: "q1",
    text: "Discipline in practice turns effort into skill.",
    author: "PracticeGO Philosophy",
    tag: "Mindset"
  },
  {
    id: "q2",
    text: "First, solve the problem. Then, write the code.",
    author: "John Johnson",
    tag: "Problem Solving"
  },
  {
    id: "q3",
    text: "Simplicity is prerequisite for reliability.",
    author: "Edsger W. Dijkstra",
    tag: "Engineering"
  },
  {
    id: "q4",
    text: "An algorithm must be seen to be believed.",
    author: "Donald Knuth",
    tag: "Algorithms"
  },
  {
    id: "q5",
    text: "Small, consistent iterations beat sporadic bursts of intensity.",
    author: "PracticeGO Principle",
    tag: "Habits"
  },
  {
    id: "q6",
    text: "Premature optimization is the root of all evil.",
    author: "Donald Knuth",
    tag: "Optimization"
  },
  {
    id: "q7",
    text: "Make it work, make it right, make it fast.",
    author: "Kent Beck",
    tag: "Methodology"
  },
  {
    id: "q8",
    text: "Mathematics is the art of giving the same name to different things.",
    author: "Henri Poincaré",
    tag: "Mathematics"
  },
  {
    id: "q9",
    text: "The best error message is the one that never needs to show up.",
    author: "Ken Thompson",
    tag: "Design"
  },
  {
    id: "q10",
    text: "Understanding time complexity is knowing what not to compute.",
    author: "PracticeGO Algorithms",
    tag: "Complexity"
  },
  {
    id: "q11",
    text: "To iterate is human, to recurse divine.",
    author: "L. Peter Deutsch",
    tag: "Recursion"
  },
  {
    id: "q12",
    text: "Clean code always looks like it was written by someone who cares.",
    author: "Michael Feathers",
    tag: "Craftsmanship"
  }
];

const QUOTE_HISTORY_KEY = "practicego_quote_history";
const CURRENT_QUOTE_KEY = "practicego_session_quote";

/**
 * Returns a quote for the current session.
 * Guarantees that the quote will not repeat until the full collection has been shown once.
 * Preserves the cycle across application launches.
 */
export function getSessionQuote(): Quote {
  try {
    // Check if session already has a quote assigned for this tab/load
    const existing = sessionStorage.getItem(CURRENT_QUOTE_KEY);
    if (existing) {
      const parsed = JSON.parse(existing) as Quote;
      if (parsed && parsed.id) return parsed;
    }

    // Load persistent history from localStorage
    const historyRaw = localStorage.getItem(QUOTE_HISTORY_KEY);
    let shownIds: string[] = historyRaw ? JSON.parse(historyRaw) : [];

    // If all quotes have been shown, reset the history cycle
    if (shownIds.length >= QUOTE_LIBRARY.length) {
      shownIds = [];
    }

    // Find available quotes not yet in this cycle
    const available = QUOTE_LIBRARY.filter(q => !shownIds.includes(q.id));
    
    // Pick the next quote deterministically or semi-randomly from available
    const selected = available.length > 0
      ? available[Math.floor(Math.random() * available.length)]
      : QUOTE_LIBRARY[0];

    // Update history
    shownIds.push(selected.id);
    localStorage.setItem(QUOTE_HISTORY_KEY, JSON.stringify(shownIds));
    sessionStorage.setItem(CURRENT_QUOTE_KEY, JSON.stringify(selected));

    return selected;
  } catch {
    // Fallback if storage unavailable
    return QUOTE_LIBRARY[0];
  }
}

