import { useId, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import './SearchableSelect.css'

type Option = { value: string; label: string }
type Props = {
  label: string
  value: string
  options: Option[]
  onChange: (value: string) => void
  placeholder: string
  disabled?: boolean
  allowCustom?: boolean
}

export default function SearchableSelect({ label, value, options, onChange, placeholder, disabled, allowCustom }: Props) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const [showAll, setShowAll] = useState(false)
  const term = showAll ? '' : value.trim().toLowerCase()
  const matches = options.filter(option => option.label.toLowerCase().includes(term) || option.value.toLowerCase().includes(term))
  const visible = matches.slice(0, 60)
  const expanded = open && !disabled
  const selected = visible[active]

  function choose(option: Option) {
    onChange(option.label)
    setOpen(false)
    setActive(-1)
    setShowAll(false)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'Escape') {
      setOpen(false); setActive(-1)
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!expanded) { setOpen(true); setShowAll(true); setActive(-1); return }
      if (visible.length) {
        const next = event.key === 'ArrowDown' ? Math.min(active + 1, visible.length - 1) : Math.max(active < 0 ? visible.length - 1 : active - 1, 0)
        setActive(next)
        input.current?.ownerDocument.getElementById(`${id}-option-${next}`)?.scrollIntoView?.({ block: 'nearest' })
      }
    } else if (event.key === 'Enter' && expanded) {
      event.preventDefault()
      if (selected) choose(selected)
      else if (allowCustom) setOpen(false)
      else if (visible.length === 1) choose(visible[0])
    }
  }

  return <div className="searchable-select" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) { setOpen(false); setActive(-1) }
  }}>
    <label htmlFor={id}>{label}</label>
    <div className="searchable-select-row">
      <input id={id} ref={input} role="combobox" aria-autocomplete="list" aria-expanded={expanded} aria-controls={`${id}-list`} aria-activedescendant={expanded && selected ? `${id}-option-${active}` : undefined} autoComplete="off" required maxLength={allowCustom ? 100 : 160} disabled={disabled} value={value} placeholder={placeholder} onFocus={() => { setOpen(true); setShowAll(true); setActive(-1) }} onChange={event => { onChange(event.target.value); setShowAll(false); setOpen(true); setActive(-1) }} onKeyDown={onKeyDown} />
      <button type="button" className="secondary" disabled={disabled} aria-label={`Show ${label.toLowerCase()} options`} aria-expanded={expanded} onMouseDown={event => event.preventDefault()} onClick={() => { if (expanded) setOpen(false); else { input.current?.focus(); setShowAll(true); setOpen(true); setActive(-1) } }}>▾</button>
    </div>
    <div hidden={!expanded} className="searchable-select-popup">
      <ul role="listbox" id={`${id}-list`} aria-label={`${label} suggestions`}>
        {expanded && visible.map((option, index) => <li key={option.value} id={`${id}-option-${index}`} role="option" aria-selected={index === active} onMouseDown={event => event.preventDefault()} onClick={() => choose(option)}>{option.label}</li>)}
      </ul>
      {expanded && !visible.length && <p className="small muted">{allowCustom ? 'No matching suggestion. You can use your typed city.' : 'No matching country.'}</p>}
      {expanded && matches.length > visible.length && <p className="small muted">Type to narrow the suggestions.</p>}
    </div>
  </div>
}
