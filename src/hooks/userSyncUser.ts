import { useUser } from "@clerk/clerk-react";
import { useEffect } from "react";
import { useAuthFetch } from "./useAuthFetch";

export default function useSyncUser() {
  const { user, isLoaded } = useUser();
  const authFetch = useAuthFetch();

  useEffect(() => {
    if (!isLoaded || !user) return;

    // The backend reads the profile from Clerk using the session token.
    authFetch(`${import.meta.env.VITE_API_URL}/api/users/sync`, {
      method: "POST",
    }).catch((err) => console.error("User sync failed:", err));
  }, [isLoaded, user, authFetch]);
}
