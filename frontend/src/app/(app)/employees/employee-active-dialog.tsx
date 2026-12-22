"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader } from "@/components/ui/dialog";
import { asApiError } from "@/lib/api";
import { employees } from "@/lib/endpoints";
import { useCurrentUser, useHasPermission } from "@/lib/permissions";
import type { Employee } from "@/lib/types";
import { nestedUserOf, userDisplayName, userIdOf } from "@/lib/user-helpers";

/** Whether the signed-in user may remove (or restore) this employee. */
export function useCanRemoveEmployee(employee: Partial<Employee> | null) {
  const { granted } = useHasPermission("employees_can_delete");
  const me = useCurrentUser();
  const target = nestedUserOf(employee?.user);
  if (!granted || !me || !employee) return false;
  if (userIdOf(employee.user) === me.id) return false;
  return Boolean(me.is_superuser) || !(target?.is_superuser || target?.is_staff);
}

/** Confirms removing an employee, or restoring one removed earlier. */
export function EmployeeActiveDialog({
  employee,
  mode,
  open,
  onOpenChange,
  onDone,
}: {
  employee: Employee;
  mode: "remove" | "restore";
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone?: () => void;
}) {
  const qc = useQueryClient();
  const removing = mode === "remove";
  const name = userDisplayName(employee.user);

  const toggle = useMutation({
    mutationFn: async () => {
      if (removing) await employees.remove(employee.id);
      else await employees.activate(employee.id);
    },
    onSuccess: () => {
      for (const key of ["employees", "employee", "users", "attendance-today"]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
      toast.success(removing ? `${name}: сотрудник удалён.` : `${name}: сотрудник возвращён.`);
      onOpenChange(false);
      onDone?.();
    },
    onError: (err) => toast.error(asApiError(err).message),
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[440px] p-0 overflow-hidden">
        <div className="px-6 pt-6 pb-4">
          <DialogHeader
            eyebrow="Команда"
            title={removing ? `Удалить сотрудника ${name}?` : `Вернуть сотрудника ${name}?`}
            description={
              removing
                ? "Доступ в CRM и Telegram-бот закроется, из списка команды сотрудник пропадёт. Его отметки, задачи и проекты останутся. Вернуть можно в разделе «Удалённые»."
                : "Сотрудник снова появится в команде и сможет войти со своим прежним паролем и правами."
            }
          />
        </div>
        <div className="px-6 py-3 border-t border-hairline flex items-center justify-end gap-2 bg-surface/40">
          <Button type="button" variant="ghost" size="md" onClick={() => onOpenChange(false)}>
            Отмена
          </Button>
          <Button
            type="button"
            variant={removing ? "danger" : "primary"}
            size="md"
            disabled={toggle.isPending}
            onClick={() => toggle.mutate()}
          >
            {toggle.isPending ? "Сохраняем…" : removing ? "Удалить" : "Вернуть"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
