export interface PersonAvatarFields {
  avatar_url?: string | null
  avatar_fallback_text?: string | null
}

type AvatarInput = PersonAvatarFields & { avatarUrl?: string | null }

export function personAvatarProps(value?: AvatarInput | null) {
  return {
    avatarUrl: value?.avatar_url ?? value?.avatarUrl,
    fallbackText: value?.avatar_fallback_text,
  }
}
