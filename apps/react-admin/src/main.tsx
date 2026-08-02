import React from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  Camera,
  CheckCircle2,
  Clock3,
  ShieldAlert,
} from "lucide-react";
import "./style.css";
const incidents = [
  ["INC-1048", "Motion after hours", "North Parking", "High", "Open"],
  ["INC-1047", "Camera obstruction", "Loading Bay", "Medium", "Investigating"],
  ["INC-1046", "Person detected", "Main Entrance", "Low", "Acknowledged"],
];
function App() {
  return (
    <div className="min-h-screen bg-[#080b0f] text-slate-100">
      <header className="flex h-16 items-center justify-between border-b border-slate-800 px-7">
        <div className="flex items-center gap-3">
          <span className="grid size-9 place-items-center rounded-lg bg-lime-300 text-black">
            <ShieldAlert size={19} />
          </span>
          <b className="tracking-[.15em]">SENTINEL ADMIN</b>
        </div>
        <span className="text-xs text-slate-500">
          Operations / Incident management
        </span>
      </header>
      <main className="mx-auto max-w-7xl p-7">
        <div>
          <p className="text-xs tracking-[.2em] text-lime-300">
            COMMAND CENTER
          </p>
          <h1 className="text-3xl font-semibold">Incident overview</h1>
        </div>
        <section className="my-7 grid grid-cols-4 gap-4">
          {[
            [Camera, "Online cameras", "10", "of 12"],
            [ShieldAlert, "Open incidents", "3", "needs review"],
            [Activity, "Uptime", "99.8%", "last 30 days"],
            [Clock3, "Avg. response", "2m 18s", "−14%"],
          ].map(([Icon, label, value, detail]: any) => (
            <article className="rounded-xl border border-slate-800 bg-[#10151b] p-5">
              <Icon className="mb-5 text-lime-300" size={20} />
              <p className="text-xs text-slate-500">{label}</p>
              <b className="text-2xl">{value}</b>
              <span className="ml-2 text-xs text-slate-500">{detail}</span>
            </article>
          ))}
        </section>
        <section className="overflow-hidden rounded-xl border border-slate-800 bg-[#10151b]">
          <div className="flex items-center justify-between border-b border-slate-800 p-5">
            <div>
              <h2 className="m-0 text-lg">Incident queue</h2>
              <p className="m-0 text-xs text-slate-500">
                Events requiring operator review
              </p>
            </div>
            <button className="rounded-lg bg-lime-300 px-4 py-2 text-xs font-bold text-black">
              Export report
            </button>
          </div>
          <table className="w-full text-left text-sm">
            <thead className="bg-black/20 text-xs text-slate-500">
              <tr>
                {["ID", "Event", "Camera", "Severity", "Status", "Action"].map(
                  (x) => (
                    <th className="p-4 font-medium">{x}</th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {incidents.map((i) => (
                <tr className="border-t border-slate-800">
                  <td className="p-4 font-mono text-xs text-slate-400">
                    {i[0]}
                  </td>
                  <td className="p-4 font-medium">{i[1]}</td>
                  <td className="p-4 text-slate-400">{i[2]}</td>
                  <td className="p-4">
                    <span
                      className={`rounded px-2 py-1 text-xs ${i[3] === "High" ? "bg-red-500/10 text-red-400" : i[3] === "Medium" ? "bg-amber-500/10 text-amber-300" : "bg-sky-500/10 text-sky-300"}`}
                    >
                      {i[3]}
                    </span>
                  </td>
                  <td className="p-4 text-slate-400">{i[4]}</td>
                  <td className="p-4">
                    <button className="flex items-center gap-1 text-xs text-lime-300">
                      <CheckCircle2 size={14} />
                      Acknowledge
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
