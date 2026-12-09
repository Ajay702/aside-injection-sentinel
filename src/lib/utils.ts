import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export const f3 = (x: number) => x.toFixed(3)
export const pct = (x: number, d = 1) => `${(x * 100).toFixed(d)}%`
export const int = (x: number) => x.toLocaleString('en-US')
