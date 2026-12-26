import React from "react";
export const AvatarSlot: React.FC<{src: string}> = ({src}) => <video src={src} style={{width: 420, height: 420, borderRadius: "50%"}} />;
