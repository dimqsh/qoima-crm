"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/input";
import { asApiError } from "@/lib/api";

const MIN_PASSWORD_LENGTH = 8;

/**
 * Admin-side "set a new password for someone" dialog. The old password stops
 * working at once; the admin hands the new one over.
 */
export function SetPasswordDialog({
  open,
  onOpenChange,
  eyebrow,
  accountLabel,
  hint,
  successMessage,
  save,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  eyebrow: string;
  accountLabel: string;
  hint: string;
  successMessage: string;
  save: (password: string) => Promise<unknown>;
}) {
  const [password, setPassword] = useState("");

  const mutation = useMutation({
    mutationFn: () => save(password),
    onSuccess: () => {
      toast.success(successMessage);
      onOpenChange(false);
      setPassword("");
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  const canSubmit = password.length >= MIN_PASSWORD_LENGTH && !mutation.isPending;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[440px] p-0 overflow-hidden">
        <div className="px-6 pt-6 pb-4 border-b border-hairline">
          <DialogHeader
            eyebrow={eyebrow}
            title="Сменить пароль"
            description={`Новый пароль для ${accountLabel}. Старый перестанет действовать сразу.`}
          />
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) mutation.mutate();
          }}
          className="flex flex-col gap-4 px-6 py-5"
        >
          <Field label="Новый пароль" hint={hint}>
            <Input
              type="text"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Придумайте пароль"
              autoComplete="new-password"
              autoFocus
              required
              minLength={MIN_PASSWORD_LENGTH}
            />
          </Field>
        </form>
        <div className="px-6 py-3 border-t border-hairline flex items-center justify-end gap-2 bg-surface/40">
          <Button
            type="button"
            variant="ghost"
            size="md"
            onClick={() => onOpenChange(false)}
          >
            Отмена
          </Button>
          <Button
            type="button"
            variant="primary"
            size="md"
            disabled={!canSubmit}
            onClick={() => mutation.mutate()}
          >
            {mutation.isPending ? "Сохраняем…" : "Сменить пароль"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
