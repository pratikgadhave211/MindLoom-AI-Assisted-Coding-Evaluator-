import json
import os
from pathlib import Path

import pika
from dotenv import dotenv_values

QUEUE = 'mindloom.evaluations'


def connect():
    values = dotenv_values(Path(__file__).resolve().parents[3] / '.env')
    url = os.environ.get('RABBITMQ_URL') or values.get('RABBITMQ_URL') or 'amqp://mindloom:mindloom-local-only@127.0.0.1:5672/%2F'
    parameters = pika.URLParameters(url)
    # A worker may spend minutes running tests without servicing the AMQP socket.
    parameters.heartbeat = 0
    parameters.blocked_connection_timeout = 30
    connection = pika.BlockingConnection(parameters)
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE, durable=True, arguments={'x-max-priority': 2})
    channel.confirm_delivery()
    return connection, channel


def publish(channel, submission_id, generation, priority):
    channel.basic_publish(exchange='', routing_key=QUEUE,
        body=json.dumps({'submission_id': submission_id, 'generation': generation}),
        properties=pika.BasicProperties(delivery_mode=2, priority=priority), mandatory=True)
