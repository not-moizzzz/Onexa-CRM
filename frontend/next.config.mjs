/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  // Legacy URLs from the old multi-page flow now point at the single
  // Find & Qualify Leads workspace.
  async redirects() {
    return [
      { source: "/qualified", destination: "/leads", permanent: false },
      { source: "/campaigns", destination: "/leads", permanent: false },
    ];
  },
};

export default nextConfig;
