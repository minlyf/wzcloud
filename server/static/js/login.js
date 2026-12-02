$(document).ready(function(){
	$("#userName").focus();
	$("#form1").validationEngine();
	doHandleYear();
});


function doHandleYear() {
	var myDate = new Date();
	var tYear = myDate.getFullYear();
	$("#copyyear").html(tYear);
}

function setMd5Pwd(){
	$("#md5pwd").val(md5($.trim($("#passwd").val())));
	$("#passwd").val('********');
	return true;
}

function changeImg() {
	var imgSrc = $("#imgObj");
	var url = imgSrc.attr("src");
	var timestamp = (new Date()).valueOf();
	if ((url.indexOf("?") != -1)) {
		url = url.substring(0, url.indexOf("=") + 1) + timestamp;
	} else {
		url = url + "?timestamp=" + timestamp;
	}
	imgSrc.attr("src", url);
}

function togglePasswordVisibility() {
	var passwdInput = document.getElementById('passwd');
	var icon = document.getElementById('togglePwd');
	if (passwdInput.type === 'password') {
		passwdInput.type = 'text';
		icon.classList.remove('fa-eye-slash');
		icon.classList.add('fa-eye');
	} else {
		passwdInput.type = 'password';
		icon.classList.remove('fa-eye');
		icon.classList.add('fa-eye-slash');
	}
}
