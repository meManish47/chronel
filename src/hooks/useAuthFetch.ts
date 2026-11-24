import { useAuth } from "@clerk/clerk-react";
import { useCallback } from "react";

// fetch() with the Clerk session token attached. Only use for our own API.
export function useAuthFetch() {
  const { getToken } = useAuth();

  return useCallback(
    async (url: string, init: RequestInit = {}) => {
      const token = await getToken();
      const headers = new Headers(init.headers);
      if (token) headers.set("Authorization", `Bearer ${token}`);
      return fetch(url, { ...init, headers });
    },
    [getToken],
  );
}
