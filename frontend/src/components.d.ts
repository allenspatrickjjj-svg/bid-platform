/** Phase 13.1 — public contracts for the existing components.jsx runtime. */
import type {
  CSSProperties,
  Dispatch,
  MouseEventHandler,
  ReactElement,
  ReactNode,
  SetStateAction,
} from 'react'

import type { Id, UnknownRecord } from './api'

export interface Project extends UnknownRecord {
  id: number
  name?: string
}

export interface TagProps { tone?: string; children?: ReactNode }
export function Tag(props: TagProps): ReactElement

export interface BarProps { value: number; tone?: string; style?: CSSProperties }
export function Bar(props: BarProps): ReactElement

export interface PanelProps {
  title: ReactNode
  extra?: ReactNode
  children?: ReactNode
  style?: CSSProperties
  className?: string
}
export function Panel(props: PanelProps): ReactElement

export interface PageTitleProps { title: ReactNode; sub?: ReactNode; extra?: ReactNode }
export function PageTitle(props: PageTitleProps): ReactElement

export interface StatCardProps {
  label: ReactNode
  value: ReactNode
  tone?: string
  icon?: ReactNode
  bg?: string
}
export function StatCard(props: StatCardProps): ReactElement

export interface StatGridProps { cols?: number; children?: ReactNode; style?: CSSProperties }
export function StatGrid(props: StatGridProps): ReactElement

export interface EmptyBlockProps {
  children?: ReactNode
  compact?: boolean
  style?: CSSProperties
}
export function EmptyBlock(props: EmptyBlockProps): ReactElement

export interface LoadingBlockProps { compact?: boolean; text?: ReactNode; style?: CSSProperties }
export function LoadingBlock(props: LoadingBlockProps): ReactElement

export interface EmptyRowProps extends EmptyBlockProps { cols?: number }
export function EmptyRow(props: EmptyRowProps): ReactElement

export function useProjects(reloadKey?: number): Project[]
export function useDashboard(id: Id | null | undefined, reloadKey?: number): UnknownRecord | null
export function useReload(): [number, () => void]
export function useProjectParam(
  projects: Project[],
): [number | undefined, Dispatch<SetStateAction<number | null>>]

export interface ProjectSelectProps {
  projects: Project[]
  value?: Id | null
  onChange(value: number): void
}
export function ProjectSelect(props: ProjectSelectProps): ReactElement

export type NotifyTone = 'ok' | 'err' | string
export function notify(message: string, tone?: NotifyTone): void
export function ToastHost(): ReactElement

export interface ModalProps {
  title: ReactNode
  onClose?: () => void
  children?: ReactNode
  footer?: ReactNode
  width?: number
}
export function Modal(props: ModalProps): ReactElement

export type FormFieldType = 'text' | 'number' | 'textarea' | 'select' | 'date' | string
export interface FormField {
  key: string
  label: string
  type?: FormFieldType
  options?: string[]
  required?: boolean
  half?: boolean
  full?: boolean
  placeholder?: string
  default?: unknown
  rows?: number
  hint?: ReactNode
}
export interface FormModalProps {
  title: ReactNode
  fields: FormField[]
  initial?: UnknownRecord
  onSubmit(form: UnknownRecord): Promise<unknown> | unknown
  onClose?: () => void
  width?: number
  submitText?: string
}
export function FormModal(props: FormModalProps): ReactElement

export function confirmDelete(label: string): boolean
export function EngineBadge(props: { engine?: string | null }): ReactElement

export interface AISettingsModalProps {
  onClose?: () => void
  onSaved?: (config: UnknownRecord) => void
}
export function AISettingsModal(props: AISettingsModalProps): ReactElement

export interface AddButtonProps {
  onClick?: MouseEventHandler<HTMLButtonElement>
  children?: ReactNode
}
export function AddButton(props: AddButtonProps): ReactElement

export const toneOf: {
  task(status: string): string
  match(status: string): string
}
export const NUMS: (value: unknown, defaultValue?: number) => number
