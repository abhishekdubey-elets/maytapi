"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BriefcaseBusiness, ShieldCheck } from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import type { EmployeeSettings } from "@/lib/employee-types";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { PageHeader, Spinner } from "@/components/ui/misc";
import { EmployeePlayground } from "@/components/employee/playground";
import { TeamAccess } from "@/components/employee/team-access";

const RISK: Record<
  string,
  { label: string; tone: "default" | "success" | "warning" | "destructive" }
> = {
  read_only: { label: "Read only", tone: "success" },
  low_risk_write: { label: "Low risk", tone: "default" },
  high_risk_write: { label: "Needs approval", tone: "warning" },
  critical: { label: "Critical", tone: "destructive" },
};

function errorText(e: unknown): string {
  return (e as { message?: string })?.message ?? "Something went wrong";
}

export default function EmployeePage() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["employee", "status"],
    queryFn: api.employee.status,
  });
  const tools = useQuery({
    queryKey: ["employee", "tools"],
    queryFn: api.employee.tools,
  });
  const devices = useQuery({ queryKey: ["devices"], queryFn: api.devices });

  const [form, setForm] = useState<EmployeeSettings | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (status.data && !form) setForm(status.data.settings);
  }, [status.data, form]);

  const allTools = useMemo(() => tools.data ?? [], [tools.data]);
  const allowed = useMemo(
    () => new Set(form?.allowed_tools ?? allTools.map((t) => t.name)),
    [form?.allowed_tools, allTools],
  );

  async function save(next: EmployeeSettings) {
    setSaving(true);
    try {
      const saved = await api.employee.saveSettings(next);
      setForm(saved);
      toast.success("AI employee settings saved");
      await qc.invalidateQueries({ queryKey: ["employee"] });
    } catch (e) {
      toast.error(errorText(e));
    } finally {
      setSaving(false);
    }
  }

  function toggleTool(name: string) {
    if (!form) return;
    const set = new Set(allowed);
    if (set.has(name)) set.delete(name);
    else set.add(name);
    const everything = allTools.every((t) => set.has(t.name));
    setForm({
      ...form,
      allowed_tools: everything
        ? null
        : allTools.filter((t) => set.has(t.name)).map((t) => t.name),
    });
  }

  if (status.isLoading || !form) {
    return (
      <div className="flex h-64 items-center justify-center">
        <Spinner />
      </div>
    );
  }
  if (status.isError) {
    return (
      <p className="text-sm text-destructive">{errorText(status.error)}</p>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="AI Employee"
        description="Your team operates OpenMaytapi from WhatsApp. The AI employee acts as the person messaging it, with exactly their permissions, and asks before anything risky."
        action={
          <Badge tone={form.enabled ? "success" : "default"}>
            <BriefcaseBusiness className="mr-1 h-3.5 w-3.5" />
            {form.enabled ? "Enabled" : "Off"}
          </Badge>
        }
      />

      {!status.data?.channel_configured && !form.bridge_device_id && (
        <Card className="border-amber-500/40">
          <CardContent className="py-4 text-sm text-muted-foreground">
            No WhatsApp channel yet. Either pick a QR-linked device below (no
            Meta account needed), or set the{" "}
            <code>OPENMAYTAPI_WHATSAPP_CLOUD_*</code> variables for the official
            Cloud API (see docs/WHATSAPP_INTEGRATION.md).
          </CardContent>
        </Card>
      )}

      <EmployeePlayground enabled={Boolean(status.data?.settings.enabled)} />

      <div className="grid gap-6 lg:grid-cols-2">
        <TeamAccess status={status.data} />

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5" /> Organization settings
            </CardTitle>
            <CardDescription>
              Requires the agent:write permission. Changes are audited.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(e) =>
                  setForm({ ...form, enabled: e.target.checked })
                }
              />
              Enable the AI employee for this organization
            </label>
            <div>
              <Label>WhatsApp channel</Label>
              <select
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                value={form.bridge_device_id ?? ""}
                onChange={(e) =>
                  setForm({ ...form, bridge_device_id: e.target.value || null })
                }
              >
                <option value="">
                  {status.data?.channel_configured
                    ? "Meta WhatsApp Cloud API (official)"
                    : "Meta Cloud API (not configured)"}
                </option>
                {(devices.data ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    QR-linked device: {d.name}
                    {d.phone_number ? ` (+${d.phone_number})` : ""} — {d.status}
                  </option>
                ))}
              </select>
              {form.bridge_device_id && (
                <p className="mt-1.5 text-xs text-amber-600 dark:text-amber-400">
                  Team members message this device&apos;s number. Use a spare
                  number, not a personal one — messages to it go to the AI
                  employee (never the customer agent). QR-linked automation is
                  unofficial and the number can be banned by WhatsApp; approvals
                  are typed (APPROVE code) since buttons aren&apos;t available.
                </p>
              )}
            </div>
            <div>
              <Label>Approval policy</Label>
              <select
                className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                value={form.approval_policy}
                onChange={(e) =>
                  setForm({
                    ...form,
                    approval_policy: e.target
                      .value as EmployeeSettings["approval_policy"],
                  })
                }
              >
                <option value="standard">
                  Standard — approve high-risk and critical actions
                </option>
                <option value="strict">Strict — approve every change</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label>Model override</Label>
                <Input
                  placeholder="platform default"
                  value={form.model ?? ""}
                  onChange={(e) =>
                    setForm({ ...form, model: e.target.value || null })
                  }
                />
              </div>
              <div>
                <Label>Daily token limit</Label>
                <Input
                  type="number"
                  placeholder="platform default"
                  value={form.daily_token_limit ?? ""}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      daily_token_limit: e.target.value
                        ? Number(e.target.value)
                        : null,
                    })
                  }
                />
              </div>
            </div>
            <div>
              <Label>Notes for the AI employee</Label>
              <textarea
                className="mt-1 min-h-[90px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                placeholder="e.g. Campaigns only go out between 10:00 and 20:00 IST. 'Main' means the Sales Phone device."
                value={form.instructions}
                onChange={(e) =>
                  setForm({ ...form, instructions: e.target.value })
                }
              />
            </div>
            <Button onClick={() => save(form)} disabled={saving}>
              {saving ? "Saving…" : "Save settings"}
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Tools</CardTitle>
          <CardDescription>
            An explicit whitelist over existing OpenMaytapi features. Each tool
            needs the same permission as the matching dashboard action; untick
            to remove it for everyone. Runs and approvals appear under{" "}
            <Link className="text-primary underline" href="/agent/runs">
              AI Agent → Runs
            </Link>{" "}
            and{" "}
            <Link className="text-primary underline" href="/agent/approvals">
              Approvals
            </Link>
            .
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-2 md:grid-cols-2">
            {allTools.map((t) => (
              <label
                key={t.name}
                className="flex items-start gap-3 rounded-md border border-border p-3 text-sm"
              >
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={allowed.has(t.name)}
                  onChange={() => toggleTool(t.name)}
                />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="font-mono font-medium">{t.name}</span>
                    <Badge tone={RISK[t.risk_level]?.tone ?? "default"}>
                      {RISK[t.risk_level]?.label ?? t.risk_level}
                    </Badge>
                    {!t.you_can_use && (
                      <Badge tone="default">you lack permission</Badge>
                    )}
                  </span>
                  <span className="mt-1 block text-muted-foreground">
                    {t.description}
                  </span>
                  {t.required_permissions.length > 0 && (
                    <span className="mt-1 block font-mono text-xs text-muted-foreground">
                      requires {t.required_permissions.join(", ")}
                    </span>
                  )}
                </span>
              </label>
            ))}
          </div>
          <Button
            className="mt-4"
            variant="outline"
            onClick={() => save(form)}
            disabled={saving}
          >
            Save tool selection
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
