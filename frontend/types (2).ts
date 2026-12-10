export interface Conflict { key: string; left: string; right: string }
export interface Resolution { key: string; choice: 'left' | 'right' | 'both'; note?: string }
export interface Commit { id: string; label: string; branch: string; parent?: string }
export interface PendingCommit { id: string; key: string; anchor: string; proposed: string; confidence: number; source: string }
export interface Change { key: string; from: string; to: string }
export interface Reply { id: string; text: string; memoryIds: string[] }
export interface PiiItem { id: string; text: string; tag: string; destroyed?: boolean }
export interface BudgetItem { id: string; text: string; tokens: number; summaryTokens?: number; priority: number }
export type Fate = 'kept' | 'summarized' | 'dropped';
