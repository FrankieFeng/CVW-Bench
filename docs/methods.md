# 37方法清单
固定模式准备40目标后重复首组参数，dynamic按接收顺序重签。准备模板按单目标列示，实际看fixture.json。历史仅说明曾有对应方法成绩，不保证本包或用户构件通过。

|方法|部署|首笔字段样例|参数|初始化模板|备注|链上证据|单VM|
|---|---|---|---|---|---|---|---|
|bigInput.inputSize|bigInput|{"data": "524288 chars"}|fixed|{}||仅配置，限制 04C 隔离组OOM；P3 120s无提交|历史02C|
|bigInput.inputSizeMulti|bigInput|{"part_count": "4", "data0": "262144 chars", "data1": "262144 chars", "data2": "262144 chars", "data3": "262144 chars"}|fixed|{}||仅配置，限制 04C 主机OOM；P3 120s无提交后节点2清理超时;04C 隔离组OOM；P3 120s无提交;04C 隔离组OOM；P3 未执行|历史02C|
|bigInput.ioHeavy|bigInput|{}|fixed|{}||历史有通过项|历史02C|
|compute.bigNumCal|compute|{}|fixed|{}||历史有通过项|历史02C|
|compute.hashCal|compute|{}|fixed|{}||历史有通过项|历史02C|
|compute.normalCal|compute|{}|fixed|{}||历史有通过项|历史02C|
|erc721.accountTokens|erc721|{"account": "40 chars"}|fixed|{"erc721.mint": 1}||历史有通过项|历史02C|
|erc721.approve|erc721|{"to": "40 chars", "tokenId": "1"}|dynamic|{"erc721.mint": 1, "erc721.setApprovalForAll2": 1}|正式前独立授权|历史有通过项|历史02C|
|erc721.balanceOf|erc721|{"account": "40 chars"}|fixed|{"erc721.mint": 1}||实测40|历史02C|
|erc721.getApproved|erc721|{"tokenId": "1"}|fixed|{"erc721.mint": 1}||历史有通过项|历史02C|
|erc721.mint|erc721|{"to": "40 chars", "tokenId": "1", "metadata": "http://chainmaker.org.cn/"}|dynamic|{}||历史有通过项|历史02C|
|erc721.mint2|erc721|{"to": "40 chars", "tokenId": "1", "metadata": "http://chainmaker.org.cn/"}|dynamic|{}||历史有通过项|历史02C|
|erc721.name|erc721|{}|fixed|{}||历史有通过项|历史02C|
|erc721.ownerOf|erc721|{"tokenId": "1"}|fixed|{"erc721.mint": 1}||实测20000|实测5批|
|erc721.setApprovalForAll2|erc721|{"approvalFrom": "40 chars"}|dynamic|{}||历史有通过项|历史02C|
|erc721.symbol|erc721|{}|fixed|{}||历史有通过项|历史02C|
|erc721.tokenLatestTxInfo|erc721|{"tokenId": "1"}|fixed|{"erc721.mint": 1}||历史有通过项|历史02C|
|erc721.tokenMetadata|erc721|{"tokenId": "1"}|fixed|{"erc721.mint": 1}||历史有通过项|历史02C|
|erc721.tokenURI|erc721|{"tokenId": "1"}|fixed|{"erc721.mint": 1}||历史有通过项|历史02C|
|erc721.transferFrom|erc721|{"from": "40 chars", "to": "40 chars", "tokenId": "1"}|dynamic|{"erc721.mint": 1, "erc721.setApprovalForAll2": 1}||历史有通过项|历史02C|
|exchange.buyNow|identity+erc721+exchange|{"from": "40 chars", "to": "40 chars", "tokenId": "1", "metadata": "http://chainmaker.org.cn/"}|dynamic|{}|跨合约，等待排空|历史有通过项，限制 05未执行；04C排空不足|历史02C|
|fact.findByFileHash|fact|{"file_hash": "64 chars"}|fixed|{"fact.save": 1}||历史有通过项|历史02C|
|fact.save|fact|{"file_hash": "64 chars", "file_name": "aoteman.jpg", "time": "1792827547"}|dynamic|{}||历史有通过项|历史02C|
|fact.saveAndFindByFileHash|fact|{"file_hash": "64 chars", "file_name": "aoteman.jpg", "time": "1792827547"}|dynamic|{}||历史有通过项|历史02C|
|identity.addWriteList|identity|{"address": "40 chars"}|dynamic|{}||历史有通过项|历史02C|
|identity.address|identity|{}|fixed|{}||历史有通过项|历史02C|
|identity.alterAdminAddress|identity|{"address": "40 chars"}|dynamic|{}|06证书五地址前缀|历史有通过项|历史02C|
|identity.callerAddress|identity|{}|fixed|{}||历史有通过项，限制 120s停块，取实例失败日志|历史02C|
|identity.isApprovedUser|identity|{"address": "40 chars"}|fixed|{"identity.addWriteList": 1}||历史有通过项|历史02C|
|identity.removeWriteList|identity|{"address": "40 chars"}|dynamic|{"identity.addWriteList": 1}||历史有通过项|历史02C|
|itinerary.queryHistory|itinerary|{"phone": "13800000000", "itinerary": "71 chars"}|fixed|{"itinerary.save": 1}||仅配置，限制 资格已补；DAG超时方法本轮排除;高度5 DAG验证超时|历史02C|
|itinerary.save|itinerary|{"phone": "13800000000", "itinerary": "71 chars"}|dynamic|{}||历史有通过项|历史02C|
|itinerary.saveAndQueryHistory|itinerary|{"phone": "13800000000", "itinerary": "71 chars"}|dynamic|{"itinerary.save": 1}||历史有通过项|历史02C|
|raffle.query|raffle|{}|fixed|{"raffle.registerAll": 1}||历史有通过项|历史02C|
|raffle.raffle|raffle|{"level": "1", "timestamp": "1700000000"}|dynamic|{}|库存准备阻塞|仅配置，限制 registerAll覆盖；名单事件超限，无等价分批准备|历史02C|
|raffle.registRaffle|raffle|{"peoples": "86 chars", "level": "1", "timestamp": "1700000000"}|dynamic|{}||历史有通过项|历史02C|
|raffle.registerAll|raffle|{"peoples": "86 chars"}|dynamic|{}||历史有通过项|历史02C|
