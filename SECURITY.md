# Security Policy

## Reporting a vulnerability

Please **don't open a public issue** for security problems.

Report them privately through GitHub instead: go to the repo's **Security**
tab and click **Report a vulnerability**. Include what you found, how to
reproduce it, and what an attacker could do with it.

You should get a reply within 7 days. Once a fix is deployed, I'm happy to
credit you in the release notes if you'd like.

## Supported versions

Only the latest `main` branch (the deployed version) gets security fixes.

## Scope

In scope: the frontend, the Express backend, the FastAPI AI service, and the
deploy config in this repo.

Out of scope: vulnerabilities in third-party services (Clerk, AWS, Pinecone,
Groq, Gemini, LangFuse, Render), which should go to those vendors.
