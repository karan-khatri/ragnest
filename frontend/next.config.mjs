/** @type {import('next').NextConfig} */
const nextConfig = {
  images: {
    unoptimized: true,
  },
  // Lets the Docker build copy just .next/standalone instead of the full
  // node_modules tree - see frontend/Dockerfile.
  output: "standalone",
}

export default nextConfig
