/**
 * SectionHeader — a small uppercase, letter-spaced muted label for a subsection within a bordered summary panel.
 * Renders its `children` as a styled `<p>`.
 * Lives in `components/misc/`; used by the Studio (Build step) and Lab (Review step) wizards' final review panels.
 */
import type { ReactNode } from 'react'

interface Props {
  children: ReactNode
}

export default function SectionHeader({ children }: Props) {
  return <p className="text-xs font-semibold text-content-muted uppercase tracking-wide mb-3">{children}</p>
}
