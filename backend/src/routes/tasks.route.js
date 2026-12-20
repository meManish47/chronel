import express from "express";
import pool from "../db/index.js";
import { validateIdParam } from "../middleware/auth.js";

const router = express.Router();
router.param("id", validateIdParam);

// GET ALL TASKS
router.get("/", async (req, res) => {
  const { rows } = await pool.query(
    "SELECT * FROM tasks WHERE user_id = $1 ORDER BY created_at DESC",
    [req.dbUserId],
  );
  const normalized = rows.map((task) => ({
    id: task.id,
    user_id: task.user_id,
    title: task.title,
    description: task.description,
    due_date: task.due_date
      ? task.due_date.toISOString().split("T")[0]
      : null,
    status: task.status,
    priority: task.priority,
    tags: task.tags ?? [],
    createdAt: task.created_at?.toISOString(),
    completedAt: task.completed_at?.toISOString() ?? null,
  }));
  res.json(normalized);
});

// ADD TASK
router.post("/", async (req, res) => {
  const { title, description, due_date, priority, tags } = req.body;

  // const tagNames = tags?.map((tag) => tag.name) || [];
  // console.log("Received tags:", tagNames);
  // console.log("Received tags object:", tags);
  const { rows } = await pool.query(
    `INSERT INTO tasks 
    (user_id, title, description, due_date, priority, status, tags)
    VALUES ($1, $2, $3, $4::DATE, $5, 'pending', $6)
    RETURNING *`,
    [req.dbUserId, title, description, due_date, priority, tags || []],
  );

  const task = rows[0];

  res.json({
    id: task.id,
    user_id: task.user_id,
    title: task.title,
    description: task.description,
    due_date: task.due_date,
    status: task.status,
    priority: task.priority,
    tags: task.tags,
    created_at: task.created_at,
  });
});

// UPDATE TASK
router.put("/:id", async (req, res) => {
  const { id } = req.params;
  const { title, description, status } = req.body;

  const { rows } = await pool.query(
    `UPDATE tasks
     SET title=$1, description=$2, status=$3
     WHERE id=$4 AND user_id=$5 RETURNING *`,
    [title, description, status, id, req.dbUserId],
  );
  if (rows.length === 0) {
    return res.status(404).json({ error: "Task not found." });
  }

  res.json(rows[0]);
});

// DELETE TASK
router.delete("/:id", async (req, res) => {
  const { id } = req.params;
  const { rowCount } = await pool.query(
    "DELETE FROM tasks WHERE id=$1 AND user_id=$2",
    [id, req.dbUserId],
  );
  if (rowCount === 0) {
    return res.status(404).json({ error: "Task not found." });
  }
  res.sendStatus(204);
});

// UPDATE TASK STATUS
router.patch("/:id/status", async (req, res) => {
  const { id } = req.params;
  const { status } = req.body;
  const { rows } = await pool.query(
    `UPDATE tasks
     SET status=$1
      WHERE id=$2 AND user_id=$3 RETURNING *`,
    [status, id, req.dbUserId],
  );
  if (rows.length === 0) {
    return res.status(404).json({ error: "Task not found." });
  }
  const task = rows[0];
  res.json({
    id: task.id,
    user_id: task.user_id,
    title: task.title,
    description: task.description,
    due_date: task.due_date
      ? task.due_date.toISOString().split("T")[0]
      : null,
    status: task.status,
    priority: task.priority,
    tags: task.tags ?? [],
    createdAt: task.created_at?.toISOString(),
    completedAt: task.completed_at?.toISOString() ?? null,
  });
});

export default router;
