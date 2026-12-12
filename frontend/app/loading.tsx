import { Dots, FullPageMessage } from "./FullPageMessage";

/**
 * Shown while the positions page waits on its fetch — up to 15 seconds,
 * and that whole time would otherwise be a blank screen.
 *
 * Deliberately not a skeleton of the positions table: console-shell
 * replaces that table wholesale, so a skeleton shaped like it would be
 * rewritten in the next change. Same full-page treatment as the error
 * page, so a cold start reads as one continuous screen rather than two
 * unrelated ones.
 */
export default function Loading() {
  return (
    <FullPageMessage
      title="正在连接后端"
      body="后端在无请求 15 分钟后会休眠，冷启动需要几十秒。这一步最多等 15 秒。"
    >
      <Dots />
    </FullPageMessage>
  );
}
