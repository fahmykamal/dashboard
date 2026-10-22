import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { authApi } from '../../lib/api'
import type { User } from '../../lib/types'

export const sessionKey = ['session'] as const

export function useSession() {
  return useQuery({
    queryKey: sessionKey,
    queryFn: ({ signal }) => authApi.me(signal),
    retry: false,
    staleTime: 60_000,
  })
}

export function useLogin() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: authApi.login,
    onSuccess: (data) => {
      client.setQueryData(sessionKey, data.user)
    },
  })
}

export function useRegister() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: authApi.register,
    onSuccess: (data) => {
      client.setQueryData(sessionKey, data.user)
    },
  })
}

export function useLogout() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: authApi.logout,
    onSuccess: () => {
      client.setQueryData<User | null>(sessionKey, null)
      client.clear()
    },
  })
}
