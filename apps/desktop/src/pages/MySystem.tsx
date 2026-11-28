import { useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { CATEGORY_LABEL, dateTime, relTime } from "../lib/format";
import { useResource } from "../lib/hooks";
import type { HardwareComponent, SystemProfile } from "../lib/types";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, ExtLink, KV, Loading, PageHeader, Section, Tag } from "../components/ui";

const CATEGORY_ORDER = ["gpu", "wifi", "bluetooth", "ethernet", "chipset", "audio", "storage", "other"];

export default function MySystem() {
  const { dataVersion } = useApp();
  const scan = useResource(() => api.latestScan(), [dataVersion]);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string>();

  const rescan = async () => {
    setScanning(true);
    setError(undefined);
    try {
      await api.scan();
      await scan.reload();
    } catch (e) {
      setError(String((e as Error).message ?? e));
    } finally {
      setScanning(false);
    }
  };

  const p = scan.data?.profile;
  return (
    <>
      <PageHeader
        title="My System"
        subtitle={p ? `Scanned ${relTime(p.scanned_at)} in ${(p.scan_duration_ms / 1000).toFixed(1)} s · read-only, no administrator rights used` : undefined}
        actions={
          <Button icon="scan" onClick={rescan} busy={scanning}>
            Scan again
          </Button>
        }
      />
      {error && <p className="text-avoid mb-4 text-sm">{error}</p>}
      {scan.loading && !scan.data ? (
        <Loading label="Reading local scan" />
      ) : scan.error ? (
        <ErrorNote error={scan.error} onRetry={scan.reload} />
      ) : !p ? (
        <Section>
          <EmptyState icon="scan" title="No scan yet" action={<Button variant="primary" icon="scan" onClick={rescan} busy={scanning}>Scan this computer</Button>}>
            The scan reads hardware IDs, driver versions and OS details. It never changes drivers or settings.
          </EmptyState>
        </Section>
      ) : (
        <SystemView p={p} />
      )}
    </>
  );
}

function SystemView({ p }: { p: SystemProfile }) {
  const groups = CATEGORY_ORDER.map((c) => [c, p.components.filter((x) => x.category === c)] as const).filter(([, l]) => l.length > 0);
  const relevantPackages = p.packages;
  return (
    <div className="flex flex-col gap-5">
      {p.warnings.length > 0 && (
        <div className="border-postpone/40 bg-postpone-bg rounded-lg border px-4 py-3 text-sm">
          <p className="flex items-center gap-2 font-medium">
            <Icon name="info" className="text-postpone" /> Some details could not be read
          </p>
          <ul className="text-ink-2 mt-1.5 flex flex-col gap-0.5 pl-6">
            {p.warnings.map((w, i) => (
              <li key={i}>
                <span className="text-ink font-mono text-xs">{w.probe}</span> — {w.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Operating system">
          <KV
            rows={[
              ["Name", p.os.name],
              ["Version", [p.os.version, p.os.version_codename && `(${p.os.version_codename})`, p.os.display_version].filter(Boolean).join(" ") || null],
              ...(p.os.build ? ([["Build", <span className="font-mono text-xs">{p.os.build}</span>]] as [string, React.ReactNode][]) : []),
              ...(p.os.edition ? ([["Edition", p.os.edition]] as [string, React.ReactNode][]) : []),
              ["Kernel", p.os.kernel_version && <span className="font-mono text-xs">{p.os.kernel_version}</span>],
              ["Architecture", p.os.architecture],
            ]}
          />
        </Section>
        <Section title="Machine and firmware">
          <KV
            rows={[
              ["Manufacturer", p.machine.manufacturer],
              ["Model", p.machine.model],
              ["Product line", p.machine.family],
              ["BIOS", p.firmware.bios_version && [p.firmware.bios_vendor, p.firmware.bios_version, p.firmware.bios_date && `(${p.firmware.bios_date})`].filter(Boolean).join(" ")],
              ["Processor", p.cpu?.model && `${p.cpu.model}${p.cpu.cores ? ` · ${p.cpu.cores} cores / ${p.cpu.threads ?? "?"} threads` : ""}`],
              ...(p.cpu?.microcode ? ([["Microcode", <span className="font-mono text-xs">{p.cpu.microcode}</span>]] as [string, React.ReactNode][]) : []),
            ]}
          />
        </Section>
      </div>

      <Section title="Components and drivers" description="Hardware IDs are what UpdateGuard matches community reports against.">
        <div className="-mx-5 -my-5 overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-ink-3 border-line border-b text-left text-xs">
              <tr>
                <th className="px-5 py-2.5 font-medium">Component</th>
                <th className="px-3 py-2.5 font-medium">Hardware ID</th>
                <th className="px-3 py-2.5 font-medium">Driver</th>
                <th className="px-5 py-2.5 font-medium">Version</th>
              </tr>
            </thead>
            <tbody>
              {groups.map(([cat, list]) => (
                <ComponentGroup key={cat} cat={cat} list={list} />
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {(p.firmware.devices.length > 0 || p.firmware.available_updates.length > 0) && (
        <Section title="Firmware (fwupd / LVFS)">
          {p.firmware.available_updates.length > 0 && (
            <div className="mb-4 flex flex-col gap-2">
              {p.firmware.available_updates.map((u) => (
                <div key={u.device_name + u.available_version} className="border-line flex items-start justify-between gap-4 rounded-md border px-3 py-2 text-sm">
                  <div>
                    <p className="font-medium">{u.device_name}</p>
                    <p className="text-ink-2 font-mono text-xs">
                      {u.current_version ?? "?"} → {u.available_version}
                    </p>
                    {u.summary && <p className="text-ink-2 mt-0.5 text-xs">{u.summary}</p>}
                  </div>
                  {u.details_url && <ExtLink href={u.details_url}>Details</ExtLink>}
                </div>
              ))}
            </div>
          )}
          <ul className="grid gap-x-6 gap-y-1.5 text-sm md:grid-cols-2">
            {p.firmware.devices.map((d) => (
              <li key={d.name + d.version} className="flex justify-between gap-3">
                <span className="truncate">{d.name}</span>
                <span className="text-ink-2 font-mono text-xs">{d.version ?? "—"}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <Section title="Driver, kernel and firmware packages" description="Only packages that affect drivers are listed or uploaded.">
          {relevantPackages.length === 0 ? (
            <p className="text-ink-2 text-sm">No relevant packages detected.</p>
          ) : (
            <ul className="flex max-h-72 flex-col gap-1.5 overflow-y-auto text-sm">
              {relevantPackages.map((pk) => (
                <li key={pk.name + pk.version} className="flex justify-between gap-3">
                  <span className="truncate">{pk.name}</span>
                  <span className="text-ink-2 shrink-0 font-mono text-xs">{pk.version}</span>
                </li>
              ))}
            </ul>
          )}
          {p.dkms.length > 0 && (
            <>
              <p className="text-ink-3 mt-4 mb-1.5 text-xs font-medium">Out-of-tree kernel modules (DKMS/akmods)</p>
              <ul className="flex flex-col gap-1 text-sm">
                {p.dkms.map((d) => (
                  <li key={d.module + d.version + d.kernel} className="flex justify-between gap-3">
                    <span>{d.module}</span>
                    <span className="text-ink-2 font-mono text-xs">
                      {d.version} · {d.status}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Section>
        <Section title="Version changes" description="Detected by comparing local scans">
          <ChangeList limit={40} />
        </Section>
      </div>
      <ScanHistory />
    </div>
  );
}

function ComponentGroup({ cat, list }: { cat: string; list: HardwareComponent[] }) {
  return (
    <>
      <tr>
        <td colSpan={4} className="text-ink-3 bg-surface-2/60 px-5 py-1.5 text-xs font-medium">
          {CATEGORY_LABEL[cat] ?? cat}
        </td>
      </tr>
      {list.map((c) => (
        <tr key={c.key} className="border-line border-b last:border-0">
          <td className="px-5 py-2.5 align-top">
            <p className="font-medium">{c.product_name ?? "Unknown device"}</p>
            <p className="text-ink-3 text-xs">{c.vendor_name ?? "Unknown vendor"}</p>
          </td>
          <td className="px-3 py-2.5 align-top font-mono text-xs">
            {c.vendor_id && c.device_id ? `${c.vendor_id}:${c.device_id}` : <span className="text-ink-3 font-sans">not exposed</span>}
            {c.subsystem_vendor_id && c.subsystem_device_id && <p className="text-ink-3">sub {c.subsystem_vendor_id}:{c.subsystem_device_id}</p>}
            <p className="text-ink-3 font-sans uppercase">{c.bus}</p>
          </td>
          <td className="px-3 py-2.5 align-top">
            {c.driver?.name ? (
              <>
                <span className="font-mono text-xs">{c.driver.name}</span>
                <div className="mt-0.5 flex gap-1">{c.driver.in_tree ? <Tag>in kernel</Tag> : c.driver.provider ? <Tag>{c.driver.provider}</Tag> : null}</div>
              </>
            ) : (
              <span className="text-ink-3 text-xs">No driver bound</span>
            )}
          </td>
          <td className="px-5 py-2.5 align-top font-mono text-xs">
            {c.driver?.normalized_version ?? c.driver?.version ?? "—"}
            {c.driver?.date && <p className="text-ink-3 font-sans">{c.driver.date}</p>}
          </td>
        </tr>
      ))}
    </>
  );
}

export function ChangeList({ limit }: { limit: number }) {
  const { dataVersion } = useApp();
  const res = useResource(() => api.changes(limit), [dataVersion, limit]);
  if (res.loading && !res.data) return <Loading />;
  if (res.error) return <ErrorNote error={res.error} />;
  const list = res.data!;
  if (list.length === 0) return <p className="text-ink-2 text-sm">No changes since the first scan.</p>;
  return (
    <ul className="flex flex-col gap-2.5 text-sm">
      {list.map((c, i) => (
        <li key={i} className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="truncate">
              <span className="font-medium">{c.name}</span> <span className="text-ink-3 text-xs">{c.subject.replace("_", " ")}</span>
            </p>
            <p className="text-ink-2 font-mono text-xs break-all">
              {c.kind === "added" ? `added ${c.to}` : c.kind === "removed" ? `removed ${c.from}` : `${c.from} → ${c.to}`}
            </p>
          </div>
          <span className="text-ink-3 shrink-0 text-xs">{relTime(c.detected_at)}</span>
        </li>
      ))}
    </ul>
  );
}

function ScanHistory() {
  const { dataVersion } = useApp();
  const res = useResource(() => api.scans(20), [dataVersion]);
  if (!res.data || res.data.length < 2) return null;
  return (
    <Section title="Scan history" description="Kept locally; the latest 200 scans are retained.">
      <ul className="grid gap-x-8 gap-y-1 text-sm md:grid-cols-2">
        {res.data.map((s) => (
          <li key={s.id} className="flex justify-between">
            <span>{dateTime(s.scanned_at)}</span>
            <span className="text-ink-3 text-xs">{s.warnings ? `${s.warnings} unreadable detail${s.warnings === 1 ? "" : "s"}` : "complete"}</span>
          </li>
        ))}
      </ul>
    </Section>
  );
}
