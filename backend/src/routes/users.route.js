import express from "express";
import { clerkClient } from "@clerk/express";
import pool from "../db/index.js";

const router = express.Router();

// Name and email come from Clerk, not the request body, so they can't be spoofed.
router.post("/sync", async (req, res) => {
  try {
    const user = await clerkClient.users.getUser(req.clerkId);
    const email = user.primaryEmailAddress?.emailAddress;
    if (!email) return res.status(400).json({ error: "Missing user data" });

    const result = await pool.query(
      `
      INSERT INTO users (clerk_id, name, email)
      VALUES ($1, $2, $3)
      ON CONFLICT (clerk_id)
      DO UPDATE SET name = EXCLUDED.name, email = EXCLUDED.email
      RETURNING *;
      `,
      [req.clerkId, user.firstName, email]
    );

    res.json(result.rows[0]);
  } catch (err) {
    console.error("User sync error:", err.message);
    res.status(500).json({ error: "User sync failed." });
  }
});

export default router;
