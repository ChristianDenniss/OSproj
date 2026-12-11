/**
 * ScrollPane — simple bordered, rounded surface with a vertically-scrollable body.
 * Props: `children` and `className?` (defaults to `h-[65vh]`, overridable to set height or other classes).
 * Lives in `components/overlays/`; wrap content that needs a contained scroll region.
 */
interface Props {
  children: React.ReactNode
  className?: string
}

export default function ScrollPane({ children, className = 'h-[65vh]' }: Props) {
  return (
    <div className={`overflow-y-auto rounded-xl border border-border bg-surface px-4 py-3 ${className}`}>
      {children}
    </div>
  )
}
