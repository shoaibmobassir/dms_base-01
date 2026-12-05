import type { ReactNode } from "react";
import { Theme } from "@astryxdesign/core/theme";
import { LinkProvider } from "@astryxdesign/core/Link";
import { forwardRef } from "react";
import { Link as RouterLink } from "react-router-dom";
import { themes, defaultThemeSlug } from "@/astryx-themes";
import { useTheme } from "@/lib/theme";

/** Astryx links render through React Router, so `href="/matters"` stays inside the SPA (basename /ui). */
type AnchorProps = React.AnchorHTMLAttributes<HTMLAnchorElement> & { href?: string };
const AppLink = forwardRef<HTMLAnchorElement, AnchorProps>(function AppLink({ href = "", ...rest }, ref) {
  const external = /^(https?:|mailto:|tel:|#)/.test(href) || href.startsWith("/api/");
  if (external) return <a ref={ref} href={href} {...rest} />;
  return <RouterLink ref={ref} to={href} {...rest} />;
});

/** The Precentis Astryx theme, following the app's light/dark/system preference. */
export function AstryxTheme({ children }: { children: ReactNode }) {
  const { theme } = useTheme();
  return (
    <Theme theme={themes[defaultThemeSlug]} mode={theme}>
      <LinkProvider component={AppLink as never}>{children}</LinkProvider>
    </Theme>
  );
}
