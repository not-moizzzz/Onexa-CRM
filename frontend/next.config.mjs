/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  // The lead tables were replaced by Campaigns (see docs/OUTREACH_UPGRADE.md).
  async redirects() {
    return [
      { source: "/qualified", destination: "/campaigns", permanent: false },
      { source: "/leads", destination: "/campaigns", permanent: false },
    ];
  },
};

export default nextConfig;
