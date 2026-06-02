export function formatMemberSince(memberSince: string) {
  try {
    return new Date(memberSince).toLocaleDateString('en-IN', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    })
  } catch {
    return memberSince
  }
}

export function buildInitials(name: string, email?: string) {
  const source = name.trim() || email?.trim() || 'Yug User'
  const parts = source.split(/\s+/).filter(Boolean)
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return `${parts[0][0] ?? ''}${parts[1][0] ?? ''}`.toUpperCase()
}
