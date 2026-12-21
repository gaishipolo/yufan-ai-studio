import { useEffect, useRef } from 'react';
import { cn } from '@/shared/lib/cn';
import { TextInput } from '@/shared/ui';

interface InlineNameInputProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  maxLength?: number;
  className?: string;
}

/** 行内改名：进入编辑态即聚焦并选中原名，避免用户再点一次输入框。 */
export function InlineNameInput({
  label,
  value,
  onChange,
  maxLength = 80,
  className,
}: InlineNameInputProps) {
  const ref = useRef<HTMLInputElement>(null);

  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);

  return (
    <TextInput
      ref={ref}
      value={value}
      maxLength={maxLength}
      aria-label={label}
      onChange={(event) => onChange(event.target.value)}
      className={cn('h-7 min-w-0 flex-1 px-2 text-xs', className)}
    />
  );
}