import express from "express";
import cors from "cors";
import dotenv from "dotenv";
import initDB from "./models/initDb.js";
import tasksrouter from "./routes/tasks.route.js";
import usersRouter from "./routes/users.route.js";
import notesRouter from "./routes/notes.route.js";
import aiRouter from "./routes/ai.route.js";
import { verifySession, requireUser, loadDbUser } from "./middleware/auth.js";

dotenv.config();

const PORT = process.env.PORT || 5000;
const app = express();

app.use(cors());
app.use(express.json());
app.use("/api", verifySession, requireUser);
app.use("/api/users", usersRouter); // creates the DB user, so no loadDbUser
app.use("/api/tasks", loadDbUser, tasksrouter);
app.use("/api/notes", loadDbUser, notesRouter);
app.use("/api/ai", loadDbUser, aiRouter);

app.get("/", (req, res) => {

  res.send("Chronel API running 🚀");
});
await initDB();
app.listen(PORT, () => {
  console.log(`Server running on port ${PORT}`);
});
