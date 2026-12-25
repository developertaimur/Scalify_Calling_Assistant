# Scalify Calling Assistant — operator dashboard

Next.js App Router UI for the Scalify calling backend.

Start the FastAPI backend first (`python -m scalify_calling` on port 8000), then:

```powershell
cd frontend
npm install
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
npm run dev
```

Dashboard: [http://127.0.0.1:3000](http://127.0.0.1:3000)

`BACKEND_URL` in `.env.local` must point at the FastAPI origin (default `http://127.0.0.1:8000`). Do not put Retell, GLM, or Telnyx secrets in the frontend env.

Full project setup, live-call rules, and docs are in the repository root [`README.md`](../README.md).
