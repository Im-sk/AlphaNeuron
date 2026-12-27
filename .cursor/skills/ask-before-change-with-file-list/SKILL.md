---
name: ask-before-change-with-file-list
description: >-
  Before any repo or system change, ask the user for intent and list every file
  to create, edit, or delete with full paths and a one-line summary each; wait
  for explicit approval before writing or running state-changing commands. Use
  for this repository whenever the user wants controlled edits or mentions
  approvals, file lists, or "ask before changing anything."
---

# Ask before change — file list and approval

This project treats the following as **non-negotiable** (see also `.cursor/rules/ask-before-execute.mdc`).

## Instructions

1. **Intent first:** If unclear, ask whether to document, implement, or only discuss — do not assume.
2. **Before any modifying action** (file writes, creates, deletes, or shell commands that change state), output a **Proposed change set**:
   - Full paths (workspace-relative), e.g. `wiki/PROJECT.md`.
   - Per file: `create` | `edit` | `delete` and **one line** describing the change.
3. **Wait** for the user to explicitly approve that set (or revise scope). If scope grows, publish an **updated** list before touching new files.
4. After approval, **only** change files in the approved list unless the user expands scope in writing.

## Example

**Proposed changes**

| Path | Action | Summary |
|------|--------|---------|
| `wiki/EXECUTION_PLAN.md` | edit | Add checkbox under Phase 2 gate |
| `backend/app/routers/ai.py` | edit | Wire new health route |

Reply **yes** to proceed with exactly these, or say what to add/remove.
