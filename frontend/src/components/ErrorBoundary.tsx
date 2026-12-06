/** React ErrorBoundary catching unexpected render errors gracefully. */

import { Component, type ReactNode } from "react";
import { ServerErrorPage } from "../pages/ErrorPages";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  override state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  override componentDidCatch(): void {
    // Intentionally avoid logging sensitive user payloads to browser console.
  }

  override render(): ReactNode {
    if (this.state.hasError) {
      return <ServerErrorPage onRetry={() => this.setState({ hasError: false })} />;
    }
    return this.props.children;
  }
}
