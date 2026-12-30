/**
 * UI 组件桶的类型声明（index.js 为 JS 实现，这里补最小类型面）。
 * 只声明 TS 页面用到的组件 props，其余成员类型保持宽松。
 */
import type * as React from 'react'

// lucide 图标是 ForwardRefExoticComponent，用宽松签名兼容
type IconType = React.ComponentType<any>

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'outline' | 'ghost' | 'danger' | 'default'
  icon?: IconType
  loading?: boolean
}

type InputProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'size'> & {
  label?: string
  error?: string
}

type SelectProps = Omit<React.SelectHTMLAttributes<HTMLSelectElement>, 'size'> & {
  label?: string
  options?: { value: string; label: string }[]
  error?: string
}

type ModalProps = {
  isOpen: boolean
  onClose: () => void
  title?: React.ReactNode
  size?: 'small' | 'medium' | 'large'
  footer?: React.ReactNode
  children?: React.ReactNode
}

type DrawerProps = {
  isOpen: boolean
  onClose: () => void
  title?: React.ReactNode
  subtitle?: React.ReactNode
  children?: React.ReactNode
  footer?: React.ReactNode
  width?: number
  /** 鼠标进入抽屉区域后，首次离开即收回 */
  closeOnMouseLeave?: boolean
}

type DrawerFieldProps = {
  label: string
  value?: React.ReactNode
  copyable?: boolean
  emptyText?: string
  onCopied?: () => void
  onCopyError?: (error: unknown) => void
}

type DrawerSectionProps = {
  title: string
  children?: React.ReactNode
}

type TabsProps = {
  tabs: { id: string; label: string; content: React.ReactNode }[]
  activeTab: string
  onChange: (id: string) => void
  className?: string
}

type PageHeaderProps = {
  icon?: IconType
  title: string
  description?: string
}

declare const Button: React.FC<ButtonProps>
declare const Input: React.FC<InputProps>
declare const Textarea: React.FC<React.TextareaHTMLAttributes<HTMLTextAreaElement> & { label?: string }>
declare const Select: React.FC<SelectProps>
declare const Modal: React.FC<ModalProps>
declare const Drawer: React.FC<DrawerProps>
declare const DrawerField: React.FC<DrawerFieldProps>
declare const DrawerSection: React.FC<DrawerSectionProps>
declare const Card: React.FC<React.HTMLAttributes<HTMLDivElement>>
declare const Badge: React.FC<{ children?: React.ReactNode; [key: string]: unknown }>
declare const Table: React.FC<Record<string, unknown>>
declare const Checkbox: React.FC<{
  id?: string
  checked?: boolean
  onChange?: (e: { target: { checked: boolean } }) => void
  label?: string
  className?: string
}>
declare const Toast: React.FC<Record<string, unknown>>
declare const ToastContainer: React.FC<Record<string, unknown>>
declare const Alert: React.FC<Record<string, unknown>>
declare const Tabs: React.FC<TabsProps>
declare const Form: React.FC<Record<string, unknown>>
declare const ImageUpload: React.FC<Record<string, unknown>>
declare const PageHeader: React.FC<PageHeaderProps>
declare const PanelResizer: React.FC<Record<string, unknown>>

export {
  Button, Input, Textarea, Select, Modal, Drawer, DrawerField, DrawerSection, Card, Badge, Table,
  Checkbox, Toast, ToastContainer, Alert, Tabs, Form,
  ImageUpload, PageHeader, PanelResizer
}
