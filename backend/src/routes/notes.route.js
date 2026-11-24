import express from "express";
import { randomUUID } from "node:crypto";
import multer from "multer";
import {
  S3Client,
  PutObjectCommand,
  GetObjectCommand,
  DeleteObjectCommand,
} from "@aws-sdk/client-s3";
import { getSignedUrl } from "@aws-sdk/s3-request-presigner";
import pool from "../db/index.js";
import aiClient from "../lib/aiClient.js";
import { validateIdParam } from "../middleware/auth.js";
const router = express.Router();
router.param("id", validateIdParam);
const upload = multer({ storage: multer.memoryStorage() });

const s3 = new S3Client({
  region: process.env.AWS_REGION || "ap-south-1",
  credentials: {
    // TODO: drop the VITE_AWS_* fallbacks once Render env vars are renamed
    accessKeyId:
      process.env.AWS_ACCESS_KEY_ID || process.env.VITE_AWS_ACCESS_KEY_ID || "",
    secretAccessKey:
      process.env.AWS_SECRET_ACCESS_KEY || process.env.VITE_AWS_SECRET || "",
  },
});

const BUCKET = process.env.AWS_BUCKET_NAME || "amzn-s3-chronel-bucket";

// ─── helpers ────────────────────────────────────────────────────────────────

// The server picks the S3 key. A client-chosen key could overwrite, or get a
// signed URL for, another user's file.
function buildS3Key(clerkId, filename) {
  const ext = (filename.match(/\.([a-z0-9]{1,5})$/i)?.[1] ?? "").toLowerCase();
  const base = filename
    .replace(/\.[^/.]+$/, "")
    .toLowerCase()
    .replace(/\s+/g, "-")
    .replace(/[^a-z0-9\-_]/g, "")
    .slice(0, 80);
  return `${clerkId}/notes/${randomUUID()}-${base || "file"}${ext && `.${ext}`}`;
}

async function freshSignedUrl(s3Key) {
  return getSignedUrl(
    s3,
    new GetObjectCommand({ Bucket: BUCKET, Key: s3Key }),
    { expiresIn: 604800 }, // 7 days
  );
}

// ─── POST /api/notes/upload ──────────────────────────────────────────────────
// multipart/form-data fields: file (binary), title
router.post("/upload", upload.single("file"), async (req, res) => {
  const { title } = req.body;
  const file = req.file;

  if (!title || !file) {
    return res.status(400).json({ error: "Missing required fields." });
  }

  try {
    const s3Key = buildS3Key(req.clerkId, file.originalname);

    // Upload raw buffer — no JSON serialisation overhead
    await s3.send(
      new PutObjectCommand({
        Bucket: BUCKET,
        Key: s3Key,
        Body: file.buffer,
        ContentType: file.mimetype,
        Metadata: {
          "user-id": String(req.dbUserId),
          title,
        },
      }),
    );

    // Presigned URL valid for 7 days — works for private buckets in the viewer
    const file_url = await freshSignedUrl(s3Key);

    const { rows } = await pool.query(
      `INSERT INTO notes (user_id, title, file_key, file_url)
       VALUES ($1, $2, $3, $4)
       RETURNING id, title, file_key, file_url, created_at`,
      [req.dbUserId, title, s3Key, file_url],
    );
    // CALLING FastApi
    aiClient
      .post("/api/pdf/process", {
        file_url: file_url,
        note_id: rows[0].id,
        clerk_id: req.clerkId,
      })
      .then(() => {
        console.log("FastAPI processing started");
      })
      .catch((err) => {
        console.error("FastAPI error:", err.message);
      });
    return res.status(201).json(rows[0]);
  } catch (err) {
    console.error("Upload error:", err);
    return res.status(500).json({ error: "Upload failed." });
  }
});

// ─── GET /api/notes ─────────────────────────────────────────────
// Returns all notes for the user, newest first.
// Refreshes presigned URLs on every fetch so they never expire in the UI.
router.get("/", async (req, res) => {

  try {
    const { rows } = await pool.query(
      `SELECT id, title, file_key, file_url, created_at
       FROM notes
       WHERE user_id = $1
       ORDER BY created_at DESC`,
      [req.dbUserId],
    );

    // Refresh every presigned URL so the viewer always gets a valid link
    const notes = await Promise.all(
      rows.map(async (note) => ({
        ...note,
        file_url: await freshSignedUrl(note.file_key),
      })),
    );

    return res.json(notes);
  } catch (err) {
    console.error("Fetch notes error:", err);
    return res.status(500).json({ error: "DB error." });
  }
});

// ─── GET /api/notes/:id/url ─────────────────────────────────────
// Returns a fresh presigned URL for a single note.
// Call this from the viewer if the URL expires mid-session.
router.get("/:id/url", async (req, res) => {
  const { id } = req.params;

  try {
    const { rows } = await pool.query(
      "SELECT file_key FROM notes WHERE id = $1 AND user_id = $2",
      [id, req.dbUserId],
    );
    if (rows.length === 0) {
      return res.status(404).json({ error: "Note not found." });
    }

    const file_url = await freshSignedUrl(rows[0].file_key);
    return res.json({ file_url });
  } catch (err) {
    console.error("Refresh URL error:", err);
    return res.status(500).json({ error: "Failed to refresh URL." });
  }
});

// ─── DELETE /api/notes/:id ───────────────────────────────────────────────────
// Removes the record from DB and deletes the object from S3.
router.delete("/:id", async (req, res) => {
  const { id } = req.params;

  try {
    const { rows } = await pool.query(
      "SELECT file_key FROM notes WHERE id = $1 AND user_id = $2",
      [id, req.dbUserId],
    );
    if (rows.length === 0) {
      return res.status(404).json({ error: "Note not found." });
    }

    const { file_key } = rows[0];

    // 1. Delete Pinecone vectors + notes_chunks via AI service (fire-and-wait)
    try {
      await aiClient.delete(`/api/pdf/${id}`);
    } catch (aiErr) {
      console.error("AI service vector delete error (non-fatal):", aiErr.message);
    }

    // 2. Remove from S3 — if this fails we keep the DB record intact
    await s3.send(new DeleteObjectCommand({ Bucket: BUCKET, Key: file_key }));

    // 3. Delete from PostgreSQL (notes_chunks cascade-deleted automatically)
    await pool.query("DELETE FROM notes WHERE id = $1 AND user_id = $2", [
      id,
      req.dbUserId,
    ]);

    return res.sendStatus(204);
  } catch (err) {
    console.error("Delete error:", err);
    return res.status(500).json({ error: "Delete failed." });
  }
});

export default router;
