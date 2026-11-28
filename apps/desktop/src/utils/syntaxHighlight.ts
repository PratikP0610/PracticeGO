/**
 * Lightweight, zero-dependency syntax highlighter for Java and JavaScript.
 * Produces sanitized HTML tokens matching the PracticeGO engineering theme.
 */

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

export function highlightCode(code: string, language: 'java' | 'javascript' | 'js' = 'java'): string {
  const lines = code.split('\n');

  return lines
    .map((line) => {
      if (!line) return '&nbsp;';

      // Check comment line
      const commentIdx = line.indexOf('//');
      if (commentIdx !== -1) {
        const before = line.slice(0, commentIdx);
        const comment = line.slice(commentIdx);
        return highlightLine(before, language) + `<span style="color: #788991; font-style: italic;">${escapeHtml(comment)}</span>`;
      }

      return highlightLine(line, language);
    })
    .join('\n');
}

function highlightLine(line: string, _language: string): string {
  // Regex token matching for keywords, identifiers, types, numbers, operators
  const tokens = line.split(/(\b(?:class|public|private|static|void|int|boolean|double|for|while|if|else|return|new|null|true|false|var|let|const|function|typeof)\b|[a-zA-Z_$][a-zA-Z0-9_$]*|\b\d+\b|"[^"]*"|'[^']*'|[{}();,.<>+\-*\/=?:!&|]+|\s+)/g);

  return tokens
    .map((tok) => {
      if (!tok) return '';

      // Keywords -> Coral / Amber
      if (/^(class|public|private|static|void|int|boolean|double|for|while|if|else|return|new|null|true|false|var|let|const|function|typeof)$/.test(tok)) {
        return `<span style="color: #FF7B72; font-weight: 600;">${escapeHtml(tok)}</span>`;
      }

      // Methods / Classes -> Soft Blue
      if (/^(Solution|majorityElement|Math|System|console|out|println|nums|candidate|count)$/.test(tok)) {
        if (/^(Solution|majorityElement|Math|System|console)$/.test(tok)) {
          return `<span style="color: #79C0FF; font-weight: 600;">${escapeHtml(tok)}</span>`;
        }
        return `<span style="color: #F1F5F6;">${escapeHtml(tok)}</span>`;
      }

      // Numbers -> Cyan / Teal
      if (/^\d+$/.test(tok)) {
        return `<span style="color: #79C0FF;">${escapeHtml(tok)}</span>`;
      }

      // Strings -> Soft Ice Blue
      if (/^"[^"]*"$|^'[^']*'$/.test(tok)) {
        return `<span style="color: #A5D6FF;">${escapeHtml(tok)}</span>`;
      }

      // Operators
      if (/^[=+\-*\/?:!&|]+$/.test(tok)) {
        return `<span style="color: #F1A34A;">${escapeHtml(tok)}</span>`;
      }

      // Brackets
      if (/^[{}()\[\];]+$/.test(tok)) {
        return `<span style="color: #A6B2B8;">${escapeHtml(tok)}</span>`;
      }

      return escapeHtml(tok);
    })
    .join('');
}
