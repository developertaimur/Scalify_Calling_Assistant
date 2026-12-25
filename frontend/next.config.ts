import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Dev UI is opened as http://127.0.0.1:3000 while Next prints localhost.
  allowedDevOrigins: ["127.0.0.1", "localhost"],
};

export default nextConfig;
