export type DiffSegmentType = 'same' | 'added' | 'removed';

export interface DiffSegment {
  type: DiffSegmentType;
  text: string;
}

/**
 * Word-level diff using longest common subsequence.
 * Returns segments for the "before" side (same + removed) and the
 * "after" side (same + added) so each line can be rendered on its own row.
 */
export function wordDiff(before: string, after: string): { before: DiffSegment[]; after: DiffSegment[] } {
  const a = tokenize(before);
  const b = tokenize(after);

  // LCS table
  const n = a.length;
  const m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }

  const left: DiffSegment[] = [];
  const right: DiffSegment[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      push(left, 'same', a[i]);
      push(right, 'same', b[j]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      push(left, 'removed', a[i++]);
    } else {
      push(right, 'added', b[j++]);
    }
  }
  while (i < n) push(left, 'removed', a[i++]);
  while (j < m) push(right, 'added', b[j++]);

  return { before: left, after: right };
}

function tokenize(s: string): string[] {
  // Keep whitespace as tokens so segments can be concatenated back losslessly.
  return s.match(/\s+|[^\s]+/g) ?? [];
}

function push(list: DiffSegment[], type: DiffSegmentType, text: string) {
  const last = list[list.length - 1];
  if (last && last.type === type) last.text += text;
  else list.push({ type, text });
}
