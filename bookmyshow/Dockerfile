FROM python:3.10-slim

# Creating Application Source Code Directory
# RUN mkdir -p /usr/src/app

# Setting Home Directory for containers
WORKDIR /usr/src/app/

# Installing python dependencies
COPY requirements.txt .

ENV QCE_API_HOST=https://beta-api.quantumdatalytica.com
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt
# Copying src code to Container
COPY . .

# Execute code under Container
CMD ["python", "main.py"]
