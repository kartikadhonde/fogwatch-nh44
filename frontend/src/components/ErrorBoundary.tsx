import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  message: string
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || 'Unexpected UI error' }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('FogWatch UI error boundary caught:', error, info)
  }

  private handleReset = () => {
    this.setState({ hasError: false, message: '' })
  }

  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" className="mx-auto my-8 max-w-xl rounded-lg border border-fogred/40 bg-panel p-6 text-sm">
          <h2 className="text-base font-semibold text-fogred">Dashboard encountered a display error</h2>
          <p className="mt-2 font-mono text-xs text-fog-300">{this.state.message}</p>
          <button
            type="button"
            onClick={this.handleReset}
            className="mt-4 rounded border border-line bg-ink px-3 py-1.5 text-xs text-fog-100 hover:border-fogred/60"
          >
            Retry view
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
