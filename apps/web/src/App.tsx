import { SystemStatus } from "./components/SystemStatus";

export default function App() {
  return (
    <main className="mx-auto max-w-3xl px-6 py-16">
      <header className="mb-10">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">ResearchLens</h1>
        <p className="mt-2 text-slate-600">
          Multimodal research agent over your papers. Phase 0: the stack is up and the
          components are wired.
        </p>
      </header>
      <SystemStatus />
    </main>
  );
}
