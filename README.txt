DRAGON SPAM GUARD V2
====================

INSTALL ON UBUNTU VPS
1. Upload/extract this ZIP.
2. cd dragon_spam_guard_v2
3. chmod +x install.sh start.sh
4. ./install.sh
5. At the END enter Discord Bot Token and Admin User ID.
6. Run: ./start.sh

DISCORD DEVELOPER PORTAL INTENTS
- Message Content Intent: ON
- Server Members Intent: ON
- Invite permissions: Moderate Members, Manage Messages, Manage Channels,
  View Channels, Send Messages, Read Message History.
- For audit/message-delete events, enable the appropriate intents.
- Put the bot role above members it should timeout. Discord server owner cannot be timed out.
- For custom spam roles, also enable Manage Roles and move the bot role above the configured spam role.
- Bot needs Manage Channels to lock/unlock text channels.

COMMANDS (main Admin ID + admins added with !g-admin-add)
!whitelist add @user
!whitelist remove @user
!whitelist list
!detect-enable
!detect-disable
!guard-status
!antilink on/off
!antimention on/off
!antiraid on/off
!anticaps on/off
!antiflood on/off
!log-channel #channel
!warn @user reason
!warnings @user
!lockdown
!unlockdown
!dm @user message
!g-admin-add @user
!g-admin-remove @user
!g-admin-list
!g-spam-channel-add #channel
!g-spam-channel-remove #channel
!g-spam-channel-list
!g-spam-role-set @role
!g-spam-role-clear
!g-set-prefix ?
!auto-msg-channel set #channel
!auto-msg-channel remove
!guard-help

DEFAULT PROTECTION
- Anti-spam: 6 messages/5 sec OR 3 identical messages/10 sec; 5-minute timeout.
- Anti-link: deletes messages containing URLs/invite links and applies timeout.
- Anti-mention: removes mass mention messages and applies timeout.
- Anti-caps: removes long messages with >=80% uppercase letters and applies timeout.
- Anti-raid: alerts configured log channel after 8 joins in 20 seconds; does not automatically punish new members.
- Anti-flood: included in anti-spam message rate checks.
- Warnings: records warnings in SQLite.
- Lockdown: temporarily denies @everyone sending messages in text channels and stores previous
  send_messages values for restoration via !unlockdown.
- DM: !dm @user message sends one admin-requested DM; command has a 5-second cooldown.

IMPORTANT
- !detect-disable disables automatic message detection; it does not disable admin commands.
- Whitelisted users bypass automatic message protections.
- Detection toggles and whitelist persist in spam_guard.db.
- Keep .env private; never share the bot token.
- Main Admin ID can add/remove server-specific bot admins with !g-admin-add and !g-admin-remove.
- !g-spam-channel-add limits spam detection to configured channels; if none are configured, all channels are monitored.
- !g-spam-role-set @role assigns that role after a successful automatic spam timeout. The role is not automatically removed later; remove it manually or clear it with !g-spam-role-clear (which only disables future assignments).
- !g-set-prefix ? changes the bot command prefix; the new prefix is stored in spam_guard.db.
- Bot presence starts as "DragonHost Bot" and alternates with "Made By Death" every 5 seconds.
- Admin announcement channel: set it with !auto-msg-channel set #channel. Admin posts in that channel stay visible there to members who can view it; the bot does not send unsolicited bulk DMs. Use !auto-msg-channel remove to disable.
- Keep .env private; never share the bot token.
