"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Copy,
  Link2,
  Share2,
  Smartphone,
  Trash2,
  Unlink,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { EmployeeStatus, LinkCode } from "@/lib/employee-types";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";

function errorText(e: unknown): string {
  return (e as { message?: string })?.message ?? "Something went wrong";
}

/** Admins add the WhatsApp numbers allowed to use the AI employee; each gets an invite only that number can use. */
export function TeamAccess({ status }: { status?: EmployeeStatus }) {
  const qc = useQueryClient();
  const { user } = useAuth();
  // agent:write admins can list the whole org; for everyone else this 403s and they manage only themselves.
  const orgIdentities = useQuery({
    queryKey: ["employee", "org-identities"],
    queryFn: api.employee.orgIdentities,
    retry: false,
  });
  const isAdmin = orgIdentities.isSuccess;
  const myIdentities = useQuery({
    queryKey: ["employee", "identities"],
    queryFn: api.employee.myIdentities,
  });
  const members = useQuery({
    queryKey: ["members"],
    queryFn: api.members,
    enabled: isAdmin,
    retry: false,
  });
  const invites = useQuery({
    queryKey: ["employee", "invites"],
    queryFn: api.employee.invites,
  });

  const [phone, setPhone] = useState("");
  const [userId, setUserId] = useState("");
  const [created, setCreated] = useState<LinkCode | null>(null);

  const botNumber =
    status?.device?.phone_number ?? status?.whatsapp_number ?? null;
  const linked = (isAdmin ? orgIdentities.data : myIdentities.data) ?? [];
  const active = linked.filter((i) => i.status === "active");
  const nameOf = (id: string) =>
    members.data?.find((m) => m.user_id === id)?.full_name;

  const refresh = () => qc.invalidateQueries({ queryKey: ["employee"] });

  const add = useMutation({
    mutationFn: () =>
      api.employee.createLinkCode({ phone, user_id: userId || undefined }),
    onSuccess: (code) => {
      setCreated(code);
      setPhone("");
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const revoke = useMutation({
    mutationFn: api.employee.revokeInvite,
    onSuccess: () => {
      toast.success("Invite revoked");
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const unlink = useMutation({
    mutationFn: api.employee.unlink,
    onSuccess: () => {
      toast.success("Number removed - it can no longer use the AI employee");
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied");
    } catch {
      toast.error("Could not copy");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Smartphone className="h-5 w-5" /> Who can use the AI employee
        </CardTitle>
        <CardDescription>
          Only numbers you add here can use the AI employee
          {botNumber ? ` (+${botNumber.replace(/^\+/, "")})` : ""}. Each gets a
          one-time invite code that works only from that number, and acts with
          the chosen team member&apos;s permissions. Everyone else is ignored.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <form
          className="grid gap-3 sm:grid-cols-[1fr,1fr,auto] sm:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (phone.trim()) add.mutate();
          }}
        >
          <div>
            <Label htmlFor="invite-phone">WhatsApp number</Label>
            <Input
              id="invite-phone"
              inputMode="tel"
              placeholder="+91 98765 43210"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="invite-user">Acts as</Label>
            <select
              id="invite-user"
              className="mt-1 h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
              value={userId}
              onChange={(e) => setUserId(e.target.value)}
              disabled={!isAdmin}
            >
              <option value="">
                Me{user?.full_name ? ` (${user.full_name})` : ""}
              </option>
              {(members.data ?? [])
                .filter((m) => m.user_id !== user?.id && m.status === "active")
                .map((m) => (
                  <option key={m.user_id} value={m.user_id}>
                    {m.full_name || m.email} — {m.role}
                  </option>
                ))}
            </select>
          </div>
          <Button
            type="submit"
            disabled={!phone.trim()}
            loading={add.isPending}
          >
            <UserPlus className="h-4 w-4" /> Add number
          </Button>
        </form>

        {created && (
          <div className="rounded-lg border border-border bg-muted/40 p-4">
            <p className="text-xs text-muted-foreground">
              Invite for {created.phone}
              {created.acts_as ? ` · acts as ${created.acts_as}` : ""} · expires{" "}
              {new Date(created.expires_at).toLocaleString()}
            </p>
            <p className="mt-1 font-mono text-2xl font-semibold tracking-widest">
              {created.code}
            </p>
            <p className="mt-2 text-sm text-muted-foreground">
              {created.instructions}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {created.share_link && (
                <a href={created.share_link} target="_blank" rel="noreferrer">
                  <Button size="sm">
                    <Share2 className="h-4 w-4" /> Send invite on WhatsApp
                  </Button>
                </a>
              )}
              {created.share_text && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => copy(created.share_text!)}
                >
                  <Copy className="h-4 w-4" /> Copy invite
                </Button>
              )}
              {created.whatsapp_link && (
                <a
                  href={created.whatsapp_link}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Button size="sm" variant="ghost">
                    <Link2 className="h-4 w-4" /> It&apos;s my number — open
                    WhatsApp
                  </Button>
                </a>
              )}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              The code is shown only once. Sent from any other number, it&apos;s
              refused.
            </p>
          </div>
        )}

        {(invites.data ?? []).length > 0 && (
          <div>
            <p className="mb-2 text-sm font-medium">Waiting for the code</p>
            <ul className="space-y-2">
              {invites.data!.map((inv) => (
                <li
                  key={inv.id}
                  className="flex items-center justify-between rounded-md border border-dashed border-border px-3 py-2 text-sm"
                >
                  <span>
                    <span className="font-mono">{inv.phone}</span>
                    <span className="ml-2 text-muted-foreground">
                      as {inv.acts_as} · until{" "}
                      {new Date(inv.expires_at).toLocaleString()}
                    </span>
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => revoke.mutate(inv.id)}
                    disabled={revoke.isPending}
                  >
                    <Trash2 className="h-4 w-4" /> Revoke
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div>
          <p className="mb-2 text-sm font-medium">Allowed numbers</p>
          {active.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No numbers yet. Add one above.
            </p>
          ) : (
            <ul className="space-y-2">
              {active.map((i) => (
                <li
                  key={i.id}
                  className="flex items-center justify-between rounded-md border border-border px-3 py-2 text-sm"
                >
                  <span>
                    <span className="font-mono">{i.number}</span>
                    {i.display_name && (
                      <span className="ml-2 text-muted-foreground">
                        {i.display_name}
                      </span>
                    )}
                    {isAdmin && (
                      <span className="ml-2 text-muted-foreground">
                        · as{" "}
                        {i.user_id === user?.id
                          ? "you"
                          : (nameOf(i.user_id) ?? "team member")}
                      </span>
                    )}
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => unlink.mutate(i.id)}
                    disabled={unlink.isPending}
                  >
                    <Unlink className="h-4 w-4" /> Remove
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
