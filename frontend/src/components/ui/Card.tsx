import type { HTMLAttributes } from 'react'

export function Card({ className = '', ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={`pop-border rounded-card bg-surface p-5 shadow-pop-lg ${className}`} {...props} />
}
