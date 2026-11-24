import axios from "axios";
import "../db/index.js"; // loads dotenv before the env reads below

// The only way to reach the AI service: every call carries the shared token.
const aiClient = axios.create({
  baseURL: process.env.AI_SERVICE_URL || "http://127.0.0.1:8000",
  headers: { "X-AI-Service-Token": process.env.AI_SERVICE_TOKEN || "" },
  timeout: 120_000, // free-tier cold starts are slow
});

export default aiClient;
