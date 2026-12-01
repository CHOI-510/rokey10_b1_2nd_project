import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "COBOT | 협동로봇 작업 도우미",
  description: "로봇 카메라, 작업 진행 상황과 조립 안내를 확인하세요.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="ko"
      className="h-full antialiased"
    >
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
