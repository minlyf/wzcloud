function searchByPara(state){
	window.location.href = SERVER_SERVLET_CONTEXT_PATH + "/redisMonitor/list?state="+state;
}

function viewDetail(redisName,redisHost) {
	window.location.href = SERVER_SERVLET_CONTEXT_PATH + "/redisMonitor/view?redisName="+redisName+"&redisHost="+redisHost;
}