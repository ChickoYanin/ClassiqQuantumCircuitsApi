"""Tests of the bookkeeping behind confirmed publishing, without RabbitMQ."""

from types import SimpleNamespace

import pytest
from pika.spec import Basic

from quantum_tasks.messaging.confirms import Confirms
from quantum_tasks.messaging.publish_error import PublishError


def ack(tag, multiple=False):
    return SimpleNamespace(method=Basic.Ack(delivery_tag=tag, multiple=multiple))


# def nack(tag):
#     return SimpleNamespace(method=Basic.Nack(delivery_tag=tag))


def test_succeeds_once_every_message_is_confirmed_in_any_order():
    confirms = Confirms(3)
    for tag in (2, 3, 1):
        confirms.on_confirm(ack(tag))

    confirms.wait(0)


# def test_one_answer_can_confirm_several_messages():
#     """With `multiple`, an answer covers its own message and all earlier ones."""
#     confirms = Confirms(3)
#     confirms.on_confirm(ack(2, multiple=True))
#     confirms.on_confirm(ack(3))
#
#     confirms.wait(0)


def test_a_missing_confirmation_is_an_error():
    """Otherwise the outbox row would be deleted although the message may be lost."""
    confirms = Confirms(3)
    confirms.on_confirm(ack(1))
    confirms.on_confirm(ack(3))

    with pytest.raises(PublishError, match="in time"):
        confirms.wait(0)


# def test_a_refused_message_is_an_error():
#     confirms = Confirms(2)
#     confirms.on_confirm(ack(1))
#     confirms.on_confirm(nack(2))
#
#     with pytest.raises(PublishError, match="could not store"):
#         confirms.wait(0)


def test_a_returned_message_is_an_error_even_though_it_is_also_confirmed():
    """RabbitMQ confirms a message that reached no queue, right after returning it."""
    confirms = Confirms(1)
    confirms.on_return(None, Basic.Return(reply_text="NO_ROUTE"), None, b"")
    confirms.on_confirm(ack(1))

    with pytest.raises(PublishError, match="NO_ROUTE"):
        confirms.wait(0)
