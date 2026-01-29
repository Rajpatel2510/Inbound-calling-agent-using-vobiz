from __future__ import annotations
import logging
from dotenv import load_dotenv
from livekit import rtc, api
from livekit.agents import (
    Agent,
    AgentSession,
    AgentServer,
    JobContext,
    RunContext,
    function_tool,
    get_job_context,
    cli,
    WorkerOptions,
    RoomInputOptions,
)
from livekit.plugins import openai, noise_cancellation
import os



load_dotenv()
logger = logging.getLogger("inbound-agent")
logger.setLevel(logging.INFO)

server = AgentServer()

class InboundRealtimeAgent(Agent):
    def __init__(self):
        super().__init__(
            instructions="""You are a helpful and friendly voice AI assistant.
            You are speaking with a caller who has dialed in to reach support.
            Be warm, professional, and helpful.
            Ask how you can assist them today."""
        )
        self.participant: rtc.RemoteParticipant | None = None

    def set_participant(self, participant: rtc.RemoteParticipant):
        self.participant = participant

    @function_tool()
    async def end_call(self, ctx: RunContext):
        """End the phone call cleanly."""
        logger.info("Ending call")

        if ctx.session.current_speech:
            await ctx.session.current_speech.wait_for_playout()

        job_ctx = get_job_context()
        await job_ctx.api.room.delete_room(
            api.DeleteRoomRequest(room=job_ctx.room.name)
        )

    @function_tool()
    async def transfer_call(self, ctx: RunContext):
        """Transfer the call to a human agent, called after confirming with the user"""
        transfer_to = os.getenv("VOBIZ_INBOUND_NUMBER")
        if not transfer_to:
            return "cannot transfer call"
 
        logger.info(f"transferring call to {transfer_to}")
        # let the message play fully before transferring
        await ctx.session.generate_reply(
            instructions="let the user know you'll be transferring them"
        )
 
        job_ctx = get_job_context()

        try:
            await job_ctx.api.sip.transfer_sip_participant(
                api.TransferSIPParticipantRequest(
                    room_name=job_ctx.room.name,
                    participant_identity=self.participant.identity,   # type: ignore
                    # transfer_to=f"tel:{transfer_to}",
                    # transfer_to=f"sip:{transfer_to}@sip.twilio.com",
                    transfer_to=f"tel:{transfer_to}",
                    play_dialtone=True
                )
            )
            logger.info(f"transferred call to {transfer_to}")

        except Exception as e:
            logger.error(f"error transferring call: {e}")
            await ctx.session.generate_reply(
                instructions=f"there was an error transferring the call. which is {str(e)} "
            )
 


@server.rtc_session(agent_name="inbound-agent")
async def entrypoint(ctx: JobContext):
    print("ENTRYPOINT TRIGGERED")
    # print(f"Participant:{self.participant}")
    logger.info(f"Inbound call room: {ctx.room.name}")


    await ctx.connect()

    agent = InboundRealtimeAgent()

    session = AgentSession(
        llm=openai.realtime.RealtimeModel(
            model="gpt-4o-realtime-preview",
            voice="alloy",  # change voice if needed
        )
    )

    # Wait for SIP caller
    participant = await ctx.wait_for_participant()
    logger.info(f"Caller joined: {participant.identity}")

    agent.set_participant(participant)

    # Start realtime conversation
    await session.start(
        agent=agent,
        room=ctx.room,
        room_input_options=RoomInputOptions(
            noise_cancellation=noise_cancellation.BVCTelephony()
        ),
    )


if __name__ == "__main__":
    cli.run_app(server)
    # cli.run_app(
    #     WorkerOptions(
    #         entrypoint_fnc=entrypoint,
    #         agent_name="inbound-agent",
    #     )
    # )
