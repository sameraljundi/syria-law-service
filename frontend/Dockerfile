# frontend/Dockerfile
FROM node:20-alpine

WORKDIR /app

# Copy package definitions
COPY package*.json ./

# Install Node dependencies
RUN npm install

# Copy the SvelteKit application
COPY . .

# Expose the Vite dev server port
EXPOSE 5173

# Start the dev server, exposing it to the Docker network
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]