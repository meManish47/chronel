import { clerkMiddleware, getAuth } from "@clerk/express";
import pool from "../db/index.js"; // also loads dotenv before the env reads below

// Verifies the Clerk session token on each request. The publishable key is
// public, so locally we can reuse the frontend's copy from the shared .env.
export const verifySession = clerkMiddleware({
  publishableKey:
    process.env.CLERK_PUBLISHABLE_KEY || process.env.VITE_CLERK_PUBLISHABLE_KEY,
  // Optional: PEM public key for verifying tokens without a network call.
  jwtKey: process.env.CLERK_JWT_KEY,
});

// JSON 401 (Clerk's own requireAuth redirects, which is wrong for an API).
export function requireUser(req, res, next) {
  const { userId } = getAuth(req);
  if (!userId) return res.status(401).json({ error: "Not signed in." });
  req.clerkId = userId;
  next();
}

// Resolves the verified Clerk ID to our users row. Use after requireUser.
export async function loadDbUser(req, res, next) {
  const { rows } = await pool.query("SELECT id FROM users WHERE clerk_id = $1", [
    req.clerkId,
  ]);
  if (rows.length === 0) {
    return res.status(404).json({ error: "User not found." });
  }
  req.dbUserId = rows[0].id;
  next();
}

const MAX_PG_INT = 2147483647;

// Returns a positive int4, or null for anything else.
export function parseId(value) {
  const id = Number(value);
  return Number.isInteger(id) && id > 0 && id <= MAX_PG_INT ? id : null;
}

// router.param handler: bad IDs look the same as missing rows.
export function validateIdParam(req, res, next, value) {
  if (parseId(value) === null) {
    return res.status(404).json({ error: "Not found." });
  }
  next();
}
