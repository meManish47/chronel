import express from "express";
import pool from "../db/index.js";
import aiClient from "../lib/aiClient.js";
import { parseId } from "../middleware/auth.js";

const router = express.Router();

// Returns the note ID only if the signed-in user owns it, else null.
async function findOwnedNoteId(rawId, dbUserId) {
  const id = parseId(rawId);
  if (id === null) return null;
  const { rows } = await pool.query(
    "SELECT id FROM notes WHERE id = $1 AND user_id = $2",
    [id, dbUserId]
  );
  return rows[0]?.id ?? null;
}

/**
 * POST /api/ai/query
 * Body: { note_id, question }
 * Proxies note chat to the AI service after checking ownership.
 */
router.post("/query", async (req, res) => {
  const { note_id, question } = req.body ?? {};
  if (typeof question !== "string" || !question.trim()) {
    return res.status(400).json({ error: "question is required." });
  }

  try {
    const noteId = await findOwnedNoteId(note_id, req.dbUserId);
    if (noteId === null) return res.status(404).json({ error: "Note not found." });

    // Trailing slash matters: without it FastAPI answers with a redirect.
    const { data } = await aiClient.post("/api/query/", {
      note_id: noteId,
      question,
    });
    return res.json(data);
  } catch (err) {
    console.error("Query error:", err.message);
    return res.status(502).json({ error: "AI service unavailable." });
  }
});

/**
 * POST /api/ai/generate-tasks
 * Body: { note_id }
 *
 * 1. Calls FastAPI to generate tasks from the note's chunks
 * 2. Bulk-inserts the tasks into PostgreSQL for the user
 * 3. Returns the created tasks
 */
router.post("/generate-tasks", async (req, res) => {
  const { note_id } = req.body ?? {};

  try {
    const noteId = await findOwnedNoteId(note_id, req.dbUserId);
    if (noteId === null) return res.status(404).json({ error: "Note not found." });

    // ── Ask FastAPI to generate tasks ─────────────────────────────────
    const aiResponse = await aiClient.post("/api/tasks/generate", {
      note_id: noteId,
    });

    const aiTasks = aiResponse.data.tasks;
    if (!Array.isArray(aiTasks) || aiTasks.length === 0) {
      return res.status(502).json({ error: "AI returned no tasks." });
    }

    // ── Bulk insert into PostgreSQL ───────────────────────────────────
    const inserted = [];
    for (const t of aiTasks) {
      const { rows } = await pool.query(
        `INSERT INTO tasks (user_id, title, description, due_date, priority, status, tags)
         VALUES ($1, $2, $3, $4::DATE, $5, 'pending', $6)
         RETURNING id, title, description, due_date, priority, status, tags, created_at`,
        [req.dbUserId, t.title, t.description, t.due_date, t.priority || "medium", []]
      );
      inserted.push({
        id: rows[0].id,
        title: rows[0].title,
        description: rows[0].description,
        dueDate: rows[0].due_date,
        status: rows[0].status,
        priority: rows[0].priority,
        tags: rows[0].tags,
        createdAt: rows[0].created_at,
      });
    }

    return res.status(201).json({ tasks: inserted, count: inserted.length });
  } catch (err) {
    console.error("Generate tasks error:", err?.response?.data || err.message);
    const detail = err?.response?.data?.detail || err.message;
    return res.status(500).json({ error: detail });
  }
});

export default router;
